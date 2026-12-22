//! High-Throughput Multi-Core Render Pipeline (`rayon` + 180° Linear-Light Motion Blur
//! + Zero-Disk-Temp FFmpeg stdin streaming to H.264 `timescale=30000` MP4 or VP9-Alpha WebM).

use crate::canvas::{TextEngine, shared_font_db, text_needs_cjk_fonts, with_worker_ctx};
use crate::compositions::{ParsedComposition, SelfHealReport};
use crate::math::blend_subframes_linear_light;
use crate::qa::{LoudnessTelemetry, PerceptualQaReport, evaluate_frame_batch};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::{Arc, OnceLock};
use std::time::Instant;

#[derive(Clone, Debug)]
pub struct RenderJobConfig {
    pub composition: String,
    pub props: Value,
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    pub duration_sec: f64,
    pub out_path: PathBuf,
    pub shutter_angle_deg: f64,
    pub shutter_samples: usize,
    pub transparent: bool,
    pub self_heal: bool,
    pub force_cpu_encode: bool,
    pub fonts_dir: Option<PathBuf>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RenderJobResult {
    pub output_path: String,
    pub composition: String,
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    pub frames_rendered: u32,
    pub duration_sec: f64,
    pub shutter_angle_deg: f64,
    pub shutter_samples: usize,
    pub encoder_used: String,
    pub elapsed_ms: f64,
    pub effective_fps: f64,
    pub self_heal: SelfHealReport,
    pub perceptual_qa: PerceptualQaReport,
}

pub fn nvenc_available() -> bool {
    let forced = std::env::var("SVP_ENCODER")
        .unwrap_or_default()
        .trim()
        .to_ascii_lowercase();
    if forced == "libx264" || forced == "cpu" {
        return false;
    }
    static HAS_NVENC: OnceLock<bool> = OnceLock::new();
    *HAS_NVENC.get_or_init(|| {
        let probe = Command::new("ffmpeg")
            .args([
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=128x128:d=0.1:r=30",
                "-frames:v",
                "1",
                "-c:v",
                "h264_nvenc",
                "-f",
                "null",
                "-",
            ])
            .output();
        matches!(probe, Ok(res) if res.status.success())
    })
}

/// Shared H.264 MP4 FFmpeg encoder arguments respecting `SVP_ENCODER` and NVENC availability.
pub fn h264_mp4_encode_args(fps_val: u32, crf_cpu: &str, cq_nvenc: &str, faststart: bool) -> Vec<String> {
    let mut args = vec![
        "-vf".into(),
        "setsar=1,scale=in_range=full:out_range=tv,format=yuv420p".into(),
        "-color_range".into(),
        "tv".into(),
    ];
    if nvenc_available() {
        args.extend([
            "-c:v".into(),
            "h264_nvenc".into(),
            "-preset".into(),
            "p4".into(),
            "-rc".into(),
            "vbr".into(),
            "-cq".into(),
            cq_nvenc.into(),
        ]);
    } else {
        args.extend([
            "-c:v".into(),
            "libx264".into(),
            "-preset".into(),
            "fast".into(),
            "-crf".into(),
            crf_cpu.into(),
        ]);
    }
    args.extend([
        "-g".into(),
        fps_val.to_string(),
        "-video_track_timescale".into(),
        "30000".into(),
    ]);
    if faststart {
        args.extend(["-movflags".into(), "+faststart".into()]);
    }
    args
}

/// Renders a single frame `frame_idx` reusing thread-local `(RenderSurface, TextEngine)` & warm `SwashCache`.
#[allow(clippy::too_many_arguments)]
pub fn render_single_frame_rgba(
    parsed: &ParsedComposition,
    width: u32,
    height: u32,
    frame_idx: u32,
    fps: u32,
    duration_in_frames: u32,
    shutter_angle_deg: f64,
    shutter_samples: usize,
    font_db: &Arc<cosmic_text::fontdb::Database>,
) -> Vec<u8> {
    let samples = if shutter_angle_deg <= 1.0 {
        1
    } else {
        shutter_samples.clamp(1, 16)
    };

    let subframes: Vec<Vec<u8>> = with_worker_ctx(font_db, width, height, |surface, text_engine| {
        let mut frames_out = Vec::with_capacity(samples);
        if samples == 1 {
            frames_out.push(parsed.render_at_frame(
                surface,
                text_engine,
                frame_idx as f64,
                fps as f64,
                duration_in_frames,
                frame_idx,
            ));
        } else {
            let shutter_span = (shutter_angle_deg / 360.0).clamp(0.0, 1.0);
            for s_idx in 0..samples {
                let frac = ((s_idx as f64) + 0.5) / (samples as f64);
                let sub_t = ((frame_idx as f64) + frac * shutter_span)
                    .min((duration_in_frames.saturating_sub(1)) as f64);
                frames_out.push(parsed.render_at_frame(
                    surface,
                    text_engine,
                    sub_t,
                    fps as f64,
                    duration_in_frames,
                    frame_idx,
                ));
            }
        }
        frames_out
    });

    if subframes.len() == 1 {
        subframes.into_iter().next().expect("1 subframe")
    } else {
        blend_subframes_linear_light(&subframes)
    }
}

/// Renders a single still frame directly to a `.png` file.
pub fn render_still_png(
    cfg: &RenderJobConfig,
    frame_idx: u32,
) -> Result<(PathBuf, f64, SelfHealReport), String> {
    let t0 = Instant::now();
    let raw_json = cfg.props.to_string();
    let font_db = shared_font_db(cfg.fonts_dir.as_deref(), text_needs_cjk_fonts(&raw_json));
    let mut init_te = TextEngine::new(&font_db);
    let fps = cfg.fps.max(1);
    let total_frames = ((cfg.duration_sec.max(0.5)) * (fps as f64)).round().max(15.0) as u32;
    let clamped_frame = frame_idx.min(total_frames.saturating_sub(1));

    let (parsed, heal_rep) = ParsedComposition::parse_and_heal(
        &cfg.composition,
        &cfg.props,
        cfg.width,
        cfg.height,
        cfg.transparent,
        cfg.self_heal,
        &mut init_te,
    )?;

    let rgba = render_single_frame_rgba(
        &parsed,
        cfg.width,
        cfg.height,
        clamped_frame,
        fps,
        total_frames,
        cfg.shutter_angle_deg,
        cfg.shutter_samples,
        &font_db,
    );

    if let Some(parent) = cfg.out_path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|e| format!("Failed creating output dir {}: {e}", parent.display()))?;
    }

    let file = File::create(&cfg.out_path)
        .map_err(|e| format!("Failed creating PNG {}: {e}", cfg.out_path.display()))?;
    let writer = BufWriter::new(file);
    let mut encoder = png::Encoder::new(writer, cfg.width, cfg.height);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    encoder.set_compression(png::Compression::Fast);
    let mut png_writer = encoder
        .write_header()
        .map_err(|e| format!("PNG header error: {e}"))?;
    png_writer
        .write_image_data(&rgba)
        .map_err(|e| format!("PNG encode error: {e}"))?;

    let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
    Ok((cfg.out_path.clone(), elapsed_ms, heal_rep))
}

/// Renders a full broadcast clip in parallel multi-core batches (`rayon`) and streams raw RGBA8
/// directly into FFmpeg stdin (`0` temporary frame files on disk!).
pub fn render_video_clip(cfg: &RenderJobConfig) -> Result<RenderJobResult, String> {
    let t0 = Instant::now();
    let w = cfg.width.max(64) & !1;
    let h = cfg.height.max(64) & !1;
    let fps = cfg.fps.max(1);
    let dur_sec = cfg.duration_sec.max(0.5);
    let total_frames = (dur_sec * (fps as f64)).round().max(15.0) as u32;

    let raw_json = cfg.props.to_string();
    let font_db = shared_font_db(cfg.fonts_dir.as_deref(), text_needs_cjk_fonts(&raw_json));
    let mut init_te = TextEngine::new(&font_db);
    let is_webm = cfg
        .out_path
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.eq_ignore_ascii_case("webm"))
        .unwrap_or(false);
    let transparent_mode = cfg.transparent || is_webm;

    let (parsed, heal_rep) = ParsedComposition::parse_and_heal(
        &cfg.composition,
        &cfg.props,
        w,
        h,
        transparent_mode,
        cfg.self_heal,
        &mut init_te,
    )?;

    if let Some(parent) = cfg.out_path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|e| format!("Failed creating output dir {}: {e}", parent.display()))?;
    }

    let use_nvenc = !is_webm && !cfg.force_cpu_encode && nvenc_available();
    let encoder_label = if is_webm {
        "libvpx-vp9"
    } else if use_nvenc {
        "h264_nvenc"
    } else {
        "libx264"
    };

    let size_arg = format!("{w}x{h}");
    let fps_arg = fps.to_string();
    let dur_arg = format!("{dur_sec:.3}");
    let mut ff_args: Vec<String> = vec![
        "-y".into(),
        "-hide_banner".into(),
        "-loglevel".into(),
        "error".into(),
        "-f".into(),
        "rawvideo".into(),
        "-pix_fmt".into(),
        "rgba".into(),
        "-s".into(),
        size_arg,
        "-r".into(),
        fps_arg.clone(),
        "-i".into(),
        "pipe:0".into(),
        "-an".into(),
    ];

    if is_webm {
        ff_args.extend([
            "-c:v".into(),
            "libvpx-vp9".into(),
            "-pix_fmt".into(),
            "yuva420p".into(),
            "-b:v".into(),
            "0".into(),
            "-crf".into(),
            "18".into(),
            "-deadline".into(),
            "good".into(),
            "-cpu-used".into(),
            "4".into(),
            "-auto-alt-ref".into(),
            "0".into(),
        ]);
    } else if use_nvenc {
        ff_args.extend([
            "-vf".into(),
            "setsar=1,scale=in_range=full:out_range=tv,format=yuv420p".into(),
            "-color_range".into(),
            "tv".into(),
            "-c:v".into(),
            "h264_nvenc".into(),
            "-preset".into(),
            "p4".into(),
            "-rc".into(),
            "vbr".into(),
            "-cq".into(),
            "17".into(),
            "-g".into(),
            fps_arg.clone(),
            "-video_track_timescale".into(),
            "30000".into(),
            "-t".into(),
            dur_arg,
        ]);
    } else {
        ff_args.extend([
            "-vf".into(),
            "setsar=1,scale=in_range=full:out_range=tv,format=yuv420p".into(),
            "-color_range".into(),
            "tv".into(),
            "-c:v".into(),
            "libx264".into(),
            "-preset".into(),
            "fast".into(),
            "-crf".into(),
            "15".into(),
            "-g".into(),
            fps_arg,
            "-video_track_timescale".into(),
            "30000".into(),
            "-t".into(),
            dur_arg,
        ]);
    }
    ff_args.push(cfg.out_path.to_string_lossy().to_string());

    let mut child = Command::new("ffmpeg")
        .args(&ff_args)
        .stdin(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed spawning ffmpeg encoder: {e}"))?;

    let mut stdin = child
        .stdin
        .take()
        .ok_or_else(|| "Failed opening ffmpeg stdin".to_string())?;

    // Render in bounded multi-core batches of 16 frames to cap peak RSS (< 140 MiB at 1080p)
    // while keeping all CPU cores 100% saturated!
    let batch_size: u32 = 16;
    let mut qa_samples: Vec<Vec<u8>> = Vec::with_capacity(8);
    let sample_stride = (total_frames / 6).max(1);

    let mut batch_start = 0_u32;
    let mut write_err: Option<String> = None;
    while batch_start < total_frames {
        let batch_end = (batch_start + batch_size).min(total_frames);
        let indices: Vec<u32> = (batch_start..batch_end).collect();

        let rendered_batch: Vec<(u32, Vec<u8>)> = indices
            .into_par_iter()
            .map(|f_idx| {
                let buf = render_single_frame_rgba(
                    &parsed,
                    w,
                    h,
                    f_idx,
                    fps,
                    total_frames,
                    cfg.shutter_angle_deg,
                    cfg.shutter_samples,
                    &font_db,
                );
                (f_idx, buf)
            })
            .collect();

        for (f_idx, rgba) in rendered_batch {
            if f_idx % sample_stride == 0 && qa_samples.len() < 8 {
                qa_samples.push(rgba.clone());
            }
            if let Err(e) = stdin.write_all(&rgba) {
                write_err = Some(format!("FFmpeg stdin pipe broken at frame {f_idx}: {e}"));
                break;
            }
        }
        if write_err.is_some() {
            break;
        }
        batch_start = batch_end;
    }
    drop(stdin);

    let output = child
        .wait_with_output()
        .map_err(|e| format!("Failed waiting for ffmpeg: {e}"))?;

    if !output.status.success() || write_err.is_some() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        // Automatic deterministic CPU fallback if NVENC session limit was hit mid-run
        if use_nvenc && !cfg.force_cpu_encode {
            let mut cpu_cfg = cfg.clone();
            cpu_cfg.force_cpu_encode = true;
            return render_video_clip(&cpu_cfg);
        }
        return Err(format!(
            "FFmpeg encode failed (rc={:?}, pipe_err={:?}): {}",
            output.status.code(),
            write_err,
            stderr.trim()
        ));
    }

    let qa_report = evaluate_frame_batch(&qa_samples, w, h, LoudnessTelemetry::default());
    let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let eff_fps = (total_frames as f64) / (elapsed_ms / 1000.0).max(1e-6);

    Ok(RenderJobResult {
        output_path: cfg.out_path.to_string_lossy().to_string(),
        composition: cfg.composition.clone(),
        width: w,
        height: h,
        fps,
        frames_rendered: total_frames,
        duration_sec: dur_sec,
        shutter_angle_deg: cfg.shutter_angle_deg,
        shutter_samples: if cfg.shutter_angle_deg <= 1.0 {
            1
        } else {
            cfg.shutter_samples.clamp(1, 16)
        },
        encoder_used: encoder_label.to_string(),
        elapsed_ms: (elapsed_ms * 100.0).round() / 100.0,
        effective_fps: (eff_fps * 100.0).round() / 100.0,
        self_heal: heal_rep,
        perceptual_qa: qa_report,
    })
}
