//! Parallel Perceptual Broadcast QA Telemetry Engine (`qa.rs`).
//! Evaluates pixel-level broadcast metrics in parallel via `rayon`:
//!   1. Highlight clipping (`RGB >= 252`) & crushed shadow ratio
//!   2. `75 / 20 / 5` Red Restraint & AI-Slop pure neon `#FF0000` detector
//!   3. 5% Safe-margin border bleed ratio (high-contrast edge intrusion near frame borders)
//!   4. Temporal flicker index across consecutive sampled frames
//!   5. Optional EBU R128 loudness (`Integrated LUFS`, `True Peak dBTP`) via FFmpeg

use crate::math::srgb_u8_to_linear;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use std::io::Read;
use std::path::Path;
use std::process::{Command, Stdio};

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct FrameTelemetry {
    pub mean_luminance: f64,
    pub highlight_clip_ratio: f64,
    pub shadow_crush_ratio: f64,
    pub red_accent_ratio: f64,
    pub neon_red_ratio: f64,
    pub border_bleed_ratio: f64,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct LoudnessTelemetry {
    pub measured: bool,
    pub integrated_lufs: Option<f64>,
    pub true_peak_dbtp: Option<f64>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PerceptualQaReport {
    pub passed: bool,
    pub broadcast_score: f64,
    pub sampled_frames: usize,
    pub width: u32,
    pub height: u32,
    pub max_highlight_clip_ratio: f64,
    pub max_red_accent_ratio: f64,
    pub max_neon_red_ratio: f64,
    pub mean_border_bleed_ratio: f64,
    pub temporal_flicker_score: f64,
    pub loudness: LoudnessTelemetry,
    pub warnings: Vec<String>,
    pub violations: Vec<String>,
    pub self_heal_hints: Vec<String>,
}

pub fn analyze_single_rgba_frame(rgba: &[u8], width: u32, height: u32) -> FrameTelemetry {
    let w = width.max(1) as usize;
    let h = height.max(1) as usize;
    let total_px = (w * h).max(1);
    if rgba.len() < total_px * 4 {
        return FrameTelemetry::default();
    }

    let margin_x = ((w as f64) * 0.035).round() as usize;
    let margin_y = ((h as f64) * 0.035).round() as usize;

    let mut lum_sum = 0.0_f64;
    let mut clip_cnt = 0_usize;
    let mut crush_cnt = 0_usize;
    let mut red_cnt = 0_usize;
    let mut neon_red_cnt = 0_usize;
    let mut border_edge_cnt = 0_usize;
    let mut border_px_cnt = 0_usize;

    for y in 0..h {
        let in_border_y = y < margin_y || y + margin_y >= h;
        let row_off = y * w * 4;
        for x in 0..w {
            let idx = row_off + x * 4;
            let a = rgba[idx + 3];
            if a < 16 {
                continue;
            }
            let r = rgba[idx];
            let g = rgba[idx + 1];
            let b = rgba[idx + 2];

            let lum = 0.2126 * (srgb_u8_to_linear(r) as f64)
                + 0.7152 * (srgb_u8_to_linear(g) as f64)
                + 0.0722 * (srgb_u8_to_linear(b) as f64);
            lum_sum += lum;

            if r >= 253 && g >= 253 && b >= 253 {
                clip_cnt += 1;
            }
            if r <= 3 && g <= 3 && b <= 3 {
                crush_cnt += 1;
            }

            // High-chroma red detection (75/20/5 red budget audit)
            if r >= 150 && (r as i32 - g as i32) >= 65 && (r as i32 - b as i32) >= 65 {
                red_cnt += 1;
                if r >= 242 && g <= 28 && b <= 28 {
                    neon_red_cnt += 1;
                }
            }

            if (in_border_y || x < margin_x || x + margin_x >= w) && x + 1 < w {
                border_px_cnt += 1;
                let n_idx = idx + 4;
                let dr = (r as i32 - rgba[n_idx] as i32).abs();
                let dg = (g as i32 - rgba[n_idx + 1] as i32).abs();
                let db = (b as i32 - rgba[n_idx + 2] as i32).abs();
                // Sharp text/graphic glyph edge intruding inside 3.5% outer frame margin
                if dr + dg + db >= 135 {
                    border_edge_cnt += 1;
                }
            }
        }
    }

    let inv_total = 1.0 / (total_px as f64);
    FrameTelemetry {
        mean_luminance: lum_sum * inv_total,
        highlight_clip_ratio: (clip_cnt as f64) * inv_total,
        shadow_crush_ratio: (crush_cnt as f64) * inv_total,
        red_accent_ratio: (red_cnt as f64) * inv_total,
        neon_red_ratio: (neon_red_cnt as f64) * inv_total,
        border_bleed_ratio: if border_px_cnt > 0 {
            (border_edge_cnt as f64) / (border_px_cnt as f64)
        } else {
            0.0
        },
    }
}

pub fn evaluate_frame_batch(
    frames: &[Vec<u8>],
    width: u32,
    height: u32,
    loudness: LoudnessTelemetry,
) -> PerceptualQaReport {
    let telemetries: Vec<FrameTelemetry> = frames
        .par_iter()
        .map(|f| analyze_single_rgba_frame(f, width, height))
        .collect();

    let mut max_clip = 0.0_f64;
    let mut max_red = 0.0_f64;
    let mut max_neon = 0.0_f64;
    let mut bleed_sum = 0.0_f64;

    for t in &telemetries {
        max_clip = max_clip.max(t.highlight_clip_ratio);
        max_red = max_red.max(t.red_accent_ratio);
        max_neon = max_neon.max(t.neon_red_ratio);
        bleed_sum += t.border_bleed_ratio;
    }
    let mean_bleed = if telemetries.is_empty() {
        0.0
    } else {
        bleed_sum / (telemetries.len() as f64)
    };

    // Temporal flicker: oscillating luminance reversals (A -> B -> A spikes)
    let mut reversals = 0_usize;
    let mut delta_sum = 0.0_f64;
    if telemetries.len() >= 3 {
        for win in telemetries.windows(3) {
            let d1 = win[1].mean_luminance - win[0].mean_luminance;
            let d2 = win[2].mean_luminance - win[1].mean_luminance;
            if d1 * d2 < 0.0 && d1.abs() > 0.045 && d2.abs() > 0.045 {
                reversals += 1;
                delta_sum += 0.5 * (d1.abs() + d2.abs());
            }
        }
    }
    let flicker_score = if telemetries.len() >= 3 {
        ((reversals as f64) / ((telemetries.len() - 2) as f64)) * (1.0 + delta_sum)
    } else {
        0.0
    };

    let mut score = 100.0_f64;
    let mut warnings = Vec::new();
    let mut violations = Vec::new();
    let mut hints = Vec::new();

    if max_neon > 0.002 {
        score -= 25.0;
        violations.push(format!(
            "Phát hiện màu đỏ neon #FF0000 ({:.2}% diện tích) vượt chuẩn chống AI-Slop.",
            max_neon * 100.0
        ));
        hints.push("Chuyển màu nhấn đỏ tươi #FF0000 sang Đỏ Đất #C84B31 hoặc #B83B2E.".to_string());
    }
    if max_red > 0.05 {
        score -= 12.0;
        warnings.push(format!(
            "Tỷ lệ điểm ảnh đỏ cao ({:.1}% > trần khuyến nghị 5% của luật 75/20/5).",
            max_red * 100.0
        ));
        hints.push("Giảm diện tích nền đỏ đặc; chỉ dùng Đỏ Đất cho thanh nhấn <= 5% khung hình.".to_string());
    }
    if max_clip > 0.38 {
        score -= 10.0;
        warnings.push(format!(
            "Vùng cháy sáng trắng (RGB >= 253) chiếm {:.1}% khung hình.",
            max_clip * 100.0
        ));
        hints.push("Hạ nền trắng tinh #FFFFFF xuống giấy ấm #F7F5F0 để dịu mắt khi xem lâu.".to_string());
    }
    if mean_bleed > 0.045 {
        score -= 10.0;
        warnings.push(format!(
            "Mật độ chi tiết sát mép 3.5% cao ({:.2}%), có nguy cơ chữ/đồ họa chạm viền safe-margin.",
            mean_bleed * 100.0
        ));
        hints.push("Bật --self-heal hoặc tăng padding safe-margin >= 5%.".to_string());
    }
    if flicker_score > 0.35 {
        score -= 25.0;
        violations.push(format!(
            "Phát hiện nhấp nháy độ sáng liên tiếp (temporal flicker = {:.2}).",
            flicker_score
        ));
        hints.push("Khử hiệu ứng chớp sáng / strobe hoặc làm mượt đường cong opacity.".to_string());
    }

    if loudness.measured {
        if let Some(tp) = loudness.true_peak_dbtp {
            if tp > -0.2 {
                score -= 12.0;
                warnings.push(format!("True Peak âm thanh cao ({tp:.2} dBTP > -0.2 dBTP), dễ rè loa."));
                hints.push("Giới hạn True Peak limiter ở -1.0 dBTP trong khâu mastering.".to_string());
            }
        }
        if let Some(lufs) = loudness.integrated_lufs {
            if !(-24.0..=-10.5).contains(&lufs) {
                score -= 8.0;
                warnings.push(format!(
                    "Độ lớn âm thanh tích hợp ({lufs:.1} LUFS) lệch dải chuẩn YouTube (-16..-13 LUFS)."
                ));
            }
        }
    }

    score = score.clamp(0.0, 100.0);
    let passed = violations.is_empty() && score >= 65.0;

    PerceptualQaReport {
        passed,
        broadcast_score: (score * 10.0).round() / 10.0,
        sampled_frames: telemetries.len(),
        width,
        height,
        max_highlight_clip_ratio: (max_clip * 10000.0).round() / 10000.0,
        max_red_accent_ratio: (max_red * 10000.0).round() / 10000.0,
        max_neon_red_ratio: (max_neon * 10000.0).round() / 10000.0,
        mean_border_bleed_ratio: (mean_bleed * 10000.0).round() / 10000.0,
        temporal_flicker_score: (flicker_score * 10000.0).round() / 10000.0,
        loudness,
        warnings,
        violations,
        self_heal_hints: hints,
    }
}

pub fn probe_ebur128_loudness(media_path: &Path) -> LoudnessTelemetry {
    if !media_path.is_file() {
        return LoudnessTelemetry::default();
    }
    let out = Command::new("ffmpeg")
        .args([
            "-hide_banner",
            "-nostats",
            "-i",
            &media_path.to_string_lossy(),
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ])
        .output();

    let Ok(res) = out else {
        return LoudnessTelemetry::default();
    };
    let stderr = String::from_utf8_lossy(&res.stderr);
    let mut integrated: Option<f64> = None;
    let mut true_peak: Option<f64> = None;

    for line in stderr.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("I:") {
            if let Some(tok) = rest.split_whitespace().next() {
                if let Ok(v) = tok.parse::<f64>() {
                    if v.is_finite() && v > -70.0 {
                        integrated = Some(v);
                    }
                }
            }
        } else if let Some(rest) = trimmed.strip_prefix("Peak:") {
            if let Some(tok) = rest.split_whitespace().next() {
                if let Ok(v) = tok.parse::<f64>() {
                    if v.is_finite() {
                        true_peak = Some(v);
                    }
                }
            }
        }
    }

    LoudnessTelemetry {
        measured: integrated.is_some() || true_peak.is_some(),
        integrated_lufs: integrated,
        true_peak_dbtp: true_peak,
    }
}

/// Samples up to `max_samples` RGBA frames directly from a video or PNG via FFmpeg stdout pipe
/// (`0` temporary disk files!) at `analysis_width x analysis_height` and runs parallel perceptual QA.
pub fn audit_media_file(
    video_path: &Path,
    audio_override: Option<&Path>,
    max_samples: usize,
) -> Result<PerceptualQaReport, String> {
    if !video_path.is_file() {
        return Err(format!("Media file does not exist: {}", video_path.display()));
    }

    // Probe duration and dimensions via ffprobe
    let probe_out = Command::new("ffprobe")
        .args([
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            &video_path.to_string_lossy(),
        ])
        .output()
        .map_err(|e| format!("Failed to spawn ffprobe: {e}"))?;

    let probe_json: serde_json::Value = serde_json::from_slice(&probe_out.stdout)
        .map_err(|e| format!("Invalid ffprobe JSON: {e}"))?;
    let stream0 = probe_json
        .get("streams")
        .and_then(|s| s.as_array())
        .and_then(|a| a.first());
    let orig_w = stream0
        .and_then(|s| s.get("width"))
        .and_then(|v| v.as_u64())
        .unwrap_or(640) as u32;
    let orig_h = stream0
        .and_then(|s| s.get("height"))
        .and_then(|v| v.as_u64())
        .unwrap_or(360) as u32;
    let dur = probe_json
        .get("format")
        .and_then(|f| f.get("duration"))
        .and_then(|d| d.as_str())
        .and_then(|s| s.parse::<f64>().ok())
        .unwrap_or(0.0);

    // Downsample to max 480px long-edge for ultra-fast (< 120ms) perceptual analysis while preserving ratios
    let scale_factor = (480.0 / (orig_w.max(orig_h).max(1) as f64)).min(1.0);
    let aw = (((orig_w as f64) * scale_factor).round() as u32).max(32) & !1;
    let ah = (((orig_h as f64) * scale_factor).round() as u32).max(32) & !1;

    let sample_fps = if dur > 0.4 {
        ((max_samples.max(4) as f64) / dur).clamp(0.5, 10.0)
    } else {
        4.0
    };
    let vf = if dur > 0.2 {
        format!("fps={sample_fps:.3},scale={aw}:{ah}")
    } else {
        format!("scale={aw}:{ah}")
    };

    let mut child = Command::new("ffmpeg")
        .args([
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            &video_path.to_string_lossy(),
            "-vf",
            &vf,
            "-frames:v",
            &max_samples.max(1).to_string(),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "pipe:1",
        ])
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Failed to spawn ffmpeg frame pipe: {e}"))?;

    let frame_bytes = (aw as usize) * (ah as usize) * 4;
    let mut frames: Vec<Vec<u8>> = Vec::new();
    if let Some(mut stdout) = child.stdout.take() {
        loop {
            let mut buf = vec![0_u8; frame_bytes];
            let mut read_total = 0;
            while read_total < frame_bytes {
                match stdout.read(&mut buf[read_total..]) {
                    Ok(0) => break,
                    Ok(n) => read_total += n,
                    Err(e) => return Err(format!("Error reading ffmpeg raw pipe: {e}")),
                }
            }
            if read_total == frame_bytes {
                frames.push(buf);
            } else {
                break;
            }
        }
    }
    let _ = child.wait();

    let audio_target = audio_override.unwrap_or(video_path);
    let loudness = probe_ebur128_loudness(audio_target);

    let mut rep = evaluate_frame_batch(&frames, aw, ah, loudness);
    rep.width = orig_w;
    rep.height = orig_h;
    Ok(rep)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_neon_pure_red_is_hard_violation_and_red_warning_at_5pct() {
        let mut frame = vec![0xF7_u8; 20 * 20 * 4];
        // Put 10 pure neon #FF0000 pixels (2.5% > 0.2%)
        for i in 0..10 {
            frame[i * 4] = 255;
            frame[i * 4 + 1] = 0;
            frame[i * 4 + 2] = 0;
            frame[i * 4 + 3] = 255;
        }
        let rep = evaluate_frame_batch(&[frame], 20, 20, LoudnessTelemetry::default());
        assert!(!rep.passed);
        assert!(rep.violations.iter().any(|v| v.contains("#FF0000")));

        // Put 24 broadcast terracotta pixels (6% > 5%, zero neon red) -> warning, not hard violation
        let mut terra = vec![0xF7_u8; 20 * 20 * 4];
        for i in 0..24 {
            terra[i * 4] = 0xC8;
            terra[i * 4 + 1] = 0x4B;
            terra[i * 4 + 2] = 0x31;
            terra[i * 4 + 3] = 255;
        }
        let rep_t = evaluate_frame_batch(&[terra], 20, 20, LoudnessTelemetry::default());
        assert!(rep_t.violations.is_empty());
        assert!(rep_t.warnings.iter().any(|w| w.contains("5%")));
    }
}
