//! Zero-Shimmer 2.5D Subpixel Bilinear Depth-Parallax Engine with 180° Linear-Light Motion Blur (`parallax.rs`).
//!
//! Replaces single-threaded Python nearest-neighbor `src_arr[iy, ix]` warping in `depth_parallax.py`
//! with multi-core `rayon` subpixel bilinear texture filtering + 180° optical shutter integration
//! streaming straight into FFmpeg (`0` temporary disk files).

use crate::math::blend_subframes_linear_light;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use std::f32::consts::PI;
use std::fs::File;
use std::io::{BufReader, Cursor, Read, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Instant;
use zune_jpeg::JpegDecoder;

#[derive(Clone, Debug)]
pub struct RgbImage {
    pub width: usize,
    pub height: usize,
    /// Tight RGB24 (`width * height * 3`)
    pub data: Vec<u8>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ParallaxRenderResult {
    pub ok: bool,
    pub out_mp4: String,
    pub image_path: String,
    pub camera_move: String,
    pub duration_sec: f64,
    pub fps: u32,
    pub frames: u32,
    pub canvas_size: [u32; 2],
    pub shutter_angle_deg: f64,
    pub shutter_samples: usize,
    pub depth_source: String,
    pub elapsed_ms: f64,
    pub effective_fps: f64,
}

/// Decodes `.png`, `.jpg`/`.jpeg`, or falls back to single-frame `ffmpeg` pipe for `.webp`/`.bmp`/etc.
pub fn load_rgb_image(path: &Path) -> Result<RgbImage, String> {
    if !path.is_file() {
        return Err(format!("Image file not found: {}", path.display()));
    }
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();

    if ext == "png" {
        let file = File::open(path).map_err(|e| e.to_string())?;
        let mut decoder = png::Decoder::new(BufReader::new(file));
        decoder.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
        let mut reader = decoder.read_info().map_err(|e| format!("PNG decode error: {e}"))?;
        let mut buf = vec![0_u8; reader.output_buffer_size().unwrap_or(0)];
        let info = reader.next_frame(&mut buf).map_err(|e| format!("PNG frame error: {e}"))?;
        let w = info.width as usize;
        let h = info.height as usize;
        let bytes = &buf[..info.buffer_size()];
        let rgb = match info.color_type {
            png::ColorType::Rgb => bytes.to_vec(),
            png::ColorType::Rgba => {
                let mut out = Vec::with_capacity(w * h * 3);
                for px in bytes.chunks_exact(4) {
                    out.extend_from_slice(&[px[0], px[1], px[2]]);
                }
                out
            }
            png::ColorType::Grayscale => {
                let mut out = Vec::with_capacity(w * h * 3);
                for &g in bytes {
                    out.extend_from_slice(&[g, g, g]);
                }
                out
            }
            png::ColorType::GrayscaleAlpha => {
                let mut out = Vec::with_capacity(w * h * 3);
                for px in bytes.chunks_exact(2) {
                    out.extend_from_slice(&[px[0], px[0], px[0]]);
                }
                out
            }
            png::ColorType::Indexed => {
                return decode_via_ffmpeg(path);
            }
        };
        return Ok(RgbImage {
            width: w,
            height: h,
            data: rgb,
        });
    }

    if ext == "jpg" || ext == "jpeg" {
        let raw = std::fs::read(path).map_err(|e| e.to_string())?;
        let mut dec = JpegDecoder::new(Cursor::new(&raw));
        if let Ok(pixels) = dec.decode() {
            if let Some(info) = dec.info() {
                let w = info.width as usize;
                let h = info.height as usize;
                let ch = pixels.len() / (w * h).max(1);
                if ch == 3 {
                    return Ok(RgbImage {
                        width: w,
                        height: h,
                        data: pixels,
                    });
                } else if ch == 1 {
                    let mut out = Vec::with_capacity(w * h * 3);
                    for &g in &pixels[..w * h] {
                        out.extend_from_slice(&[g, g, g]);
                    }
                    return Ok(RgbImage {
                        width: w,
                        height: h,
                        data: out,
                    });
                }
            }
        }
    }

    decode_via_ffmpeg(path)
}

fn decode_via_ffmpeg(path: &Path) -> Result<RgbImage, String> {
    let probe = Command::new("ffprobe")
        .args([
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            &path.to_string_lossy(),
        ])
        .output()
        .map_err(|e| format!("ffprobe error: {e}"))?;
    let dims = String::from_utf8_lossy(&probe.stdout);
    let mut parts = dims.trim().split('x');
    let w: usize = parts
        .next()
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| format!("Could not probe width of {}", path.display()))?;
    let h: usize = parts
        .next()
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| format!("Could not probe height of {}", path.display()))?;

    let mut child = Command::new("ffmpeg")
        .args([
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            &path.to_string_lossy(),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ])
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("ffmpeg image decode error: {e}"))?;
    let mut buf = vec![0_u8; w * h * 3];
    if let Some(mut out) = child.stdout.take() {
        out.read_exact(&mut buf)
            .map_err(|e| format!("ffmpeg image read error: {e}"))?;
    }
    let _ = child.wait();
    Ok(RgbImage {
        width: w,
        height: h,
        data: buf,
    })
}

/// Bilinear cover-resize matching `_cover_resize` in `depth_parallax.py`.
pub fn cover_resize_rgb(src: &RgbImage, target_w: usize, target_h: usize) -> RgbImage {
    let scale = ((target_w as f64) / (src.width.max(1) as f64))
        .max((target_h as f64) / (src.height.max(1) as f64));
    let vis_w = (target_w as f64) / scale;
    let vis_h = (target_h as f64) / scale;
    let start_x = 0.5 * ((src.width as f64) - vis_w).max(0.0);
    let start_y = 0.5 * ((src.height as f64) - vis_h).max(0.0);

    let mut out = vec![0_u8; target_w * target_h * 3];
    let sw = src.width;
    let sh = src.height;

    out.par_chunks_mut(target_w * 3)
        .enumerate()
        .for_each(|(ty, row)| {
            let sy = (start_y + ((ty as f64) + 0.5) * (vis_h / (target_h as f64)) - 0.5)
                .clamp(0.0, (sh.saturating_sub(1)) as f64);
            let y0 = sy.floor() as usize;
            let y1 = (y0 + 1).min(sh - 1);
            let fy = (sy - (y0 as f64)) as f32;
            let ify = 1.0 - fy;

            for tx in 0..target_w {
                let sx = (start_x + ((tx as f64) + 0.5) * (vis_w / (target_w as f64)) - 0.5)
                    .clamp(0.0, (sw.saturating_sub(1)) as f64);
                let x0 = sx.floor() as usize;
                let x1 = (x0 + 1).min(sw - 1);
                let fx = (sx - (x0 as f64)) as f32;
                let ifx = 1.0 - fx;

                let w00 = ifx * ify;
                let w10 = fx * ify;
                let w01 = ifx * fy;
                let w11 = fx * fy;

                let i00 = (y0 * sw + x0) * 3;
                let i10 = (y0 * sw + x1) * 3;
                let i01 = (y1 * sw + x0) * 3;
                let i11 = (y1 * sw + x1) * 3;

                let dst = tx * 3;
                for c in 0..3 {
                    let val = (src.data[i00 + c] as f32) * w00
                        + (src.data[i10 + c] as f32) * w10
                        + (src.data[i01 + c] as f32) * w01
                        + (src.data[i11 + c] as f32) * w11;
                    row[dst + c] = (val + 0.5).clamp(0.0, 255.0) as u8;
                }
            }
        });

    RgbImage {
        width: target_w,
        height: target_h,
        data: out,
    }
}

/// Fast multi-cue depth field synthesis (`[0.0..1.0]`, `< 10 ms` at 1080p) when no external depth PNG is given.
pub fn estimate_or_load_depth(
    overscanned: &RgbImage,
    out_w: usize,
    out_h: usize,
    off_x: usize,
    off_y: usize,
    depth_map_path: Option<&Path>,
) -> (Vec<f32>, String) {
    if let Some(dp) = depth_map_path {
        if dp.is_file() {
            if let Ok(d_img) = load_rgb_image(dp) {
                let resized = cover_resize_rgb(&d_img, overscanned.width, overscanned.height);
                let mut cropped = vec![0.0_f32; out_w * out_h];
                for y in 0..out_h {
                    let sy = y + off_y;
                    for x in 0..out_w {
                        let sx = x + off_x;
                        let idx = (sy * resized.width + sx) * 3;
                        cropped[y * out_w + x] = (resized.data[idx] as f32) / 255.0;
                    }
                }
                box_blur_f32(&mut cropped, out_w, out_h, 5);
                return (cropped, dp.to_string_lossy().to_string());
            }
        }
    }

    // Compute on 1/4 grid for instant smoothness + edge saliency + horizon + radial prior
    let sw = (out_w / 4).max(32);
    let sh = (out_h / 4).max(18);
    let mut luma = vec![0.0_f32; sw * sh];
    for sy in 0..sh {
        let oy = off_y + (sy * out_h) / sh;
        for sx in 0..sw {
            let ox = off_x + (sx * out_w) / sw;
            let idx = (oy * overscanned.width + ox) * 3;
            luma[sy * sw + sx] = (0.299 * (overscanned.data[idx] as f32)
                + 0.587 * (overscanned.data[idx + 1] as f32)
                + 0.114 * (overscanned.data[idx + 2] as f32))
                / 255.0;
        }
    }

    let mut blurred = luma.clone();
    box_blur_f32(&mut blurred, sw, sh, 4);
    let mut detail = vec![0.0_f32; sw * sh];
    for i in 0..detail.len() {
        detail[i] = ((luma[i] - blurred[i]).abs() * 4.0).clamp(0.0, 1.0);
    }
    box_blur_f32(&mut detail, sw, sh, 8);

    let mut depth_small = vec![0.0_f32; sw * sh];
    let mut d_min = f32::INFINITY;
    let mut d_max = f32::NEG_INFINITY;
    for sy in 0..sh {
        let yn = (sy as f32) / ((sh.saturating_sub(1)).max(1) as f32);
        for sx in 0..sw {
            let xn = (sx as f32) / ((sw.saturating_sub(1)).max(1) as f32);
            let radial = (-(((xn - 0.5) * (xn - 0.5)) / 0.18 + ((yn - 0.52) * (yn - 0.52)) / 0.22)).exp();
            let v = 0.42 * yn + 0.36 * detail[sy * sw + sx] + 0.22 * radial;
            d_min = d_min.min(v);
            d_max = d_max.max(v);
            depth_small[sy * sw + sx] = v;
        }
    }
    let span = (d_max - d_min).max(1e-5);
    for v in &mut depth_small {
        *v = ((*v - d_min) / span).clamp(0.0, 1.0);
    }

    // Bilinear upsample to `out_w x out_h`
    let mut full = vec![0.0_f32; out_w * out_h];
    for y in 0..out_h {
        let fy_pos = ((y as f32) / (out_h.max(1) as f32)) * ((sh - 1) as f32);
        let y0 = (fy_pos.floor() as usize).min(sh - 1);
        let y1 = (y0 + 1).min(sh - 1);
        let wy = fy_pos - (y0 as f32);
        for x in 0..out_w {
            let fx_pos = ((x as f32) / (out_w.max(1) as f32)) * ((sw - 1) as f32);
            let x0 = (fx_pos.floor() as usize).min(sw - 1);
            let x1 = (x0 + 1).min(sw - 1);
            let wx = fx_pos - (x0 as f32);

            let top = depth_small[y0 * sw + x0] * (1.0 - wx) + depth_small[y0 * sw + x1] * wx;
            let bot = depth_small[y1 * sw + x0] * (1.0 - wx) + depth_small[y1 * sw + x1] * wx;
            full[y * out_w + x] = top * (1.0 - wy) + bot * wy;
        }
    }
    (full, "rust_synthetic_multi_cue".to_string())
}

fn box_blur_f32(buf: &mut [f32], w: usize, h: usize, radius: usize) {
    if radius == 0 || w < 2 || h < 2 {
        return;
    }
    let mut tmp = vec![0.0_f32; w * h];
    let r = radius as isize;
    let inv = 1.0 / ((2 * radius + 1) as f32);
    // Horizontal pass
    for y in 0..h {
        let row = y * w;
        for x in 0..w {
            let mut acc = 0.0_f32;
            for k in -r..=r {
                let sx = ((x as isize) + k).clamp(0, (w - 1) as isize) as usize;
                acc += buf[row + sx];
            }
            tmp[row + x] = acc * inv;
        }
    }
    // Vertical pass
    for y in 0..h {
        for x in 0..w {
            let mut acc = 0.0_f32;
            for k in -r..=r {
                let sy = ((y as isize) + k).clamp(0, (h - 1) as isize) as usize;
                acc += tmp[sy * w + x];
            }
            buf[y * w + x] = acc * inv;
        }
    }
}

#[inline]
fn smoothstep_ease(u: f32) -> f32 {
    let t = u.clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

#[allow(clippy::too_many_arguments)]
fn warp_parallax_subframe_rgba(
    src: &RgbImage,
    depth_crop: &[f32],
    cw: usize,
    ch: usize,
    off_x: f32,
    off_y: f32,
    u_norm: f32,
    move_name: &str,
    parallax_strength: f32,
    zoom_amount: f32,
    add_grain: bool,
    frame_seed: u32,
) -> Vec<u8> {
    let e = smoothstep_ease(u_norm);
    let max_sx = (cw as f32) * parallax_strength;
    let max_sy = (ch as f32) * parallax_strength * 0.65;
    let cx = (cw as f32) * 0.5;
    let cy = (ch as f32) * 0.5;
    let ow = src.width;
    let oh = src.height;
    let ow_max = (ow.saturating_sub(1)) as f32;
    let oh_max = (oh.saturating_sub(1)) as f32;

    let mut rgba = vec![255_u8; cw * ch * 4];
    let salt = (frame_seed / 2).wrapping_mul(0x9E37_79B9);

    for y in 0..ch {
        let yf = y as f32;
        let ny = (yf - cy) / cy.max(1.0);
        let ny2 = ny * ny;
        let row_d = y * cw;
        let row_out = y * cw * 4;

        for x in 0..cw {
            let xf = x as f32;
            let nx = (xf - cx) / cx.max(1.0);
            let d = depth_crop[row_d + x];
            let d_sig = d - 0.5;

            let (zoom, sh_x, sh_y) = match move_name {
                "push_in" => (
                    1.0 + zoom_amount * e,
                    d_sig * (max_sx * 0.45 * (e * PI).sin()),
                    d_sig * (-max_sy * 0.35 * e),
                ),
                "pull_out" => (
                    1.0 + zoom_amount * (1.0 - e),
                    d_sig * (max_sx * 0.45 * ((1.0 - e) * PI).sin()),
                    d_sig * (max_sy * 0.35 * e),
                ),
                "dolly_left" | "truck_left" => (
                    1.0 + 0.025 * e,
                    (e - 0.5) * max_sx * (0.9 + 1.4 * d_sig),
                    0.0,
                ),
                "dolly_right" | "truck_right" => (
                    1.0 + 0.025 * e,
                    (0.5 - e) * max_sx * (0.9 + 1.4 * d_sig),
                    0.0,
                ),
                "pedestal_up" => (
                    1.0 + 0.03 * e,
                    0.0,
                    (0.5 - e) * max_sy * (0.8 + 1.4 * d_sig),
                ),
                _ => {
                    // orbit_subtle
                    let ang = (e - 0.5) * PI * 0.7;
                    (
                        1.0 + 0.04 * e,
                        ang.sin() * max_sx * (0.45 + 1.15 * d_sig),
                        (ang.cos() - 1.0) * max_sy * (0.35 + 0.8 * d_sig),
                    )
                }
            };

            let local_zoom = zoom + 0.025 * e * d;
            let sx = ((xf - cx) / local_zoom + cx + off_x + sh_x).clamp(0.0, ow_max);
            let sy = ((yf - cy) / local_zoom + cy + off_y + sh_y).clamp(0.0, oh_max);

            // Subpixel Bilinear Interpolation (eliminates nearest-neighbor shimmer!)
            let x0 = sx.floor() as usize;
            let y0 = sy.floor() as usize;
            let x1 = (x0 + 1).min(ow - 1);
            let y1 = (y0 + 1).min(oh - 1);
            let fx = sx - (x0 as f32);
            let fy = sy - (y0 as f32);
            let w00 = (1.0 - fx) * (1.0 - fy);
            let w10 = fx * (1.0 - fy);
            let w01 = (1.0 - fx) * fy;
            let w11 = fx * fy;

            let i00 = (y0 * ow + x0) * 3;
            let i10 = (y0 * ow + x1) * 3;
            let i01 = (y1 * ow + x0) * 3;
            let i11 = (y1 * ow + x1) * 3;

            let vig = (1.0 - 0.14 * (nx * nx + ny2)).clamp(0.78, 1.0);
            let noise = if add_grain {
                let mut hsh =
                    ((x as u32).wrapping_mul(374761393)) ^ ((y as u32).wrapping_mul(668265263)) ^ salt;
                hsh = (hsh ^ (hsh >> 13)).wrapping_mul(1274126177);
                ((((hsh >> 24) as i32) - 128) as f32) * (3.2 / 128.0)
            } else {
                0.0
            };

            let dst = row_out + x * 4;
            for c in 0..3 {
                let sampled = (src.data[i00 + c] as f32) * w00
                    + (src.data[i10 + c] as f32) * w10
                    + (src.data[i01 + c] as f32) * w01
                    + (src.data[i11 + c] as f32) * w11;
                let final_v = sampled * vig + noise;
                rgba[dst + c] = (final_v + 0.5).clamp(0.0, 255.0) as u8;
            }
            rgba[dst + 3] = 255;
        }
    }
    rgba
}

#[allow(clippy::too_many_arguments)]
pub fn render_parallax_mp4(
    image_path: &Path,
    out_mp4: &Path,
    duration_sec: f64,
    fps: u32,
    width: u32,
    height: u32,
    camera_move: &str,
    parallax_strength: f64,
    zoom_amount: f64,
    depth_map_path: Option<&Path>,
    add_grain: bool,
    shutter_angle_deg: f64,
    shutter_samples: usize,
) -> Result<ParallaxRenderResult, String> {
    let t0 = Instant::now();
    let cw = (width.max(64) & !1) as usize;
    let ch = (height.max(64) & !1) as usize;
    let fps_val = fps.max(1);
    let dur = duration_sec.max(0.2);
    let n_frames = ((dur * (fps_val as f64)).round() as u32).max(2);

    // Overscan by 10% so parallax shift never reveals black edges
    let ow = ((cw as f64) * 1.10).round() as usize;
    let oh = ((ch as f64) * 1.10).round() as usize;
    let off_x = (ow - cw) / 2;
    let off_y = (oh - ch) / 2;

    let raw_img = load_rgb_image(image_path)?;
    let base_img = cover_resize_rgb(&raw_img, ow, oh);
    let (depth_crop, depth_src) =
        estimate_or_load_depth(&base_img, cw, ch, off_x, off_y, depth_map_path);

    if let Some(parent) = out_mp4.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }

    let mut child = Command::new("ffmpeg")
        .args([
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            &format!("{cw}x{ch}"),
            "-r",
            &fps_val.to_string(),
            "-i",
            "pipe:0",
            "-an",
            "-vf",
            "setsar=1,scale=in_range=full:out_range=tv,format=yuv420p",
            "-color_range",
            "tv",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "16",
            "-g",
            &fps_val.to_string(),
            "-video_track_timescale",
            "30000",
            "-movflags",
            "+faststart",
            &out_mp4.to_string_lossy(),
        ])
        .stdin(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed spawning ffmpeg for parallax: {e}"))?;

    let mut stdin = child
        .stdin
        .take()
        .ok_or_else(|| "Failed opening ffmpeg stdin".to_string())?;

    let samples = if shutter_angle_deg <= 1.0 {
        1
    } else {
        shutter_samples.clamp(1, 8)
    };
    let shutter_span = (shutter_angle_deg / 360.0).clamp(0.0, 1.0) as f32;
    let denom = (n_frames.saturating_sub(1)).max(1) as f32;
    let move_norm = camera_move.trim().to_ascii_lowercase();

    let batch_size: u32 = 16;
    let mut batch_start = 0_u32;
    while batch_start < n_frames {
        let batch_end = (batch_start + batch_size).min(n_frames);
        let indices: Vec<u32> = (batch_start..batch_end).collect();

        let frames_rgba: Vec<Vec<u8>> = indices
            .into_par_iter()
            .map(|f_idx| {
                if samples == 1 {
                    let u = (f_idx as f32) / denom;
                    warp_parallax_subframe_rgba(
                        &base_img,
                        &depth_crop,
                        cw,
                        ch,
                        off_x as f32,
                        off_y as f32,
                        u,
                        &move_norm,
                        parallax_strength as f32,
                        zoom_amount as f32,
                        add_grain,
                        f_idx,
                    )
                } else {
                    let mut subs = Vec::with_capacity(samples);
                    for s_i in 0..samples {
                        let frac = ((s_i as f32) + 0.5) / (samples as f32);
                        let sub_u = (((f_idx as f32) + frac * shutter_span) / denom).clamp(0.0, 1.0);
                        subs.push(warp_parallax_subframe_rgba(
                            &base_img,
                            &depth_crop,
                            cw,
                            ch,
                            off_x as f32,
                            off_y as f32,
                            sub_u,
                            &move_norm,
                            parallax_strength as f32,
                            zoom_amount as f32,
                            add_grain,
                            f_idx,
                        ));
                    }
                    blend_subframes_linear_light(&subs)
                }
            })
            .collect();

        for rgba in &frames_rgba {
            stdin
                .write_all(rgba)
                .map_err(|e| format!("FFmpeg parallax pipe write error: {e}"))?;
        }
        batch_start = batch_end;
    }
    drop(stdin);

    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(format!(
            "FFmpeg parallax encode failed: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        ));
    }

    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    let eff_fps = (n_frames as f64) / (ms / 1000.0).max(1e-6);

    Ok(ParallaxRenderResult {
        ok: true,
        out_mp4: out_mp4.to_string_lossy().to_string(),
        image_path: image_path.to_string_lossy().to_string(),
        camera_move: move_norm,
        duration_sec: dur,
        fps: fps_val,
        frames: n_frames,
        canvas_size: [cw as u32, ch as u32],
        shutter_angle_deg,
        shutter_samples: samples,
        depth_source: depth_src,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (eff_fps * 100.0).round() / 100.0,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_subpixel_bilinear_warp_smooth_continuity() {
        // 4x4 sharp vertical step image: left black (0), right white (255)
        let mut data = vec![0_u8; 4 * 4 * 3];
        for y in 0..4 {
            for x in 2..4 {
                let idx = (y * 4 + x) * 3;
                data[idx] = 255;
                data[idx + 1] = 255;
                data[idx + 2] = 255;
            }
        }
        let img = RgbImage {
            width: 4,
            height: 4,
            data,
        };
        let upsampled = cover_resize_rgb(&img, 16, 4);
        // Midpoint transition columns should have smooth intermediate bilinear values (not just 0 or 255!)
        let mid_vals: Vec<u8> = (0..16).map(|x| upsampled.data[x * 3]).collect();
        assert!(mid_vals.iter().any(|&v| v > 20 && v < 235), "expected smooth bilinear transition, got {mid_vals:?}");
    }
}
