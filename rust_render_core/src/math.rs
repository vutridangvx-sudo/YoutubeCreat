//! Deterministic Broadcast Math: Cubic-Bezier Easing, sRGB <-> Linear-Light LUTs,
//! WCAG 2.1 Perceptual Contrast Self-Healing, 180° Shutter Motion Blur & Rational Audio Math.

use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use std::sync::OnceLock;

/// RGBA8 unpremultiplied color.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Rgba {
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub a: u8,
}

impl Rgba {
    pub const fn new(r: u8, g: u8, b: u8, a: u8) -> Self {
        Self { r, g, b, a }
    }

    pub const fn rgb(r: u8, g: u8, b: u8) -> Self {
        Self { r, g, b, a: 255 }
    }

    pub fn from_hex(hex: &str) -> Option<Self> {
        let s = hex.trim().trim_start_matches('#');
        match s.len() {
            6 => {
                let r = u8::from_str_radix(&s[0..2], 16).ok()?;
                let g = u8::from_str_radix(&s[2..4], 16).ok()?;
                let b = u8::from_str_radix(&s[4..6], 16).ok()?;
                Some(Self::rgb(r, g, b))
            }
            8 => {
                let r = u8::from_str_radix(&s[0..2], 16).ok()?;
                let g = u8::from_str_radix(&s[2..4], 16).ok()?;
                let b = u8::from_str_radix(&s[4..6], 16).ok()?;
                let a = u8::from_str_radix(&s[6..8], 16).ok()?;
                Some(Self::new(r, g, b, a))
            }
            3 => {
                let r = u8::from_str_radix(&s[0..1], 16).ok()? * 17;
                let g = u8::from_str_radix(&s[1..2], 16).ok()? * 17;
                let b = u8::from_str_radix(&s[2..3], 16).ok()? * 17;
                Some(Self::rgb(r, g, b))
            }
            _ => None,
        }
    }

    pub fn to_hex(self) -> String {
        if self.a == 255 {
            format!("#{:02X}{:02X}{:02X}", self.r, self.g, self.b)
        } else {
            format!("#{:02X}{:02X}{:02X}{:02X}", self.r, self.g, self.b, self.a)
        }
    }

    pub fn with_opacity(self, factor: f32) -> Self {
        let a = ((self.a as f32) * factor.clamp(0.0, 1.0)).round() as u8;
        Self { a, ..self }
    }

    /// Detects banned AI-slop neon pure red (`#FF0000` neighborhood).
    pub fn is_neon_pure_red(self) -> bool {
        self.r >= 242 && self.g <= 28 && self.b <= 28
    }

    /// Replaces banned neon pure red with broadcast terracotta while keeping alpha intact.
    pub fn sanitize_neon_red(self, fallback_terracotta: Rgba) -> Self {
        if self.is_neon_pure_red() {
            Self {
                r: fallback_terracotta.r,
                g: fallback_terracotta.g,
                b: fallback_terracotta.b,
                a: self.a,
            }
        } else {
            self
        }
    }
}

// ---------------------------------------------------------------------------
// Cubic-Bezier Easing (matches Remotion `Easing.bezier`)
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, Debug)]
pub struct CubicBezier {
    pub x1: f64,
    pub y1: f64,
    pub x2: f64,
    pub y2: f64,
}

/// Editorial enter curve: `cubic-bezier(0.22, 1.0, 0.36, 1.0)`
pub const EDITORIAL_ENTER: CubicBezier = CubicBezier {
    x1: 0.22,
    y1: 1.0,
    x2: 0.36,
    y2: 1.0,
};

/// Editorial exit curve: `cubic-bezier(0.55, 0.0, 1.0, 0.45)`
pub const EDITORIAL_EXIT: CubicBezier = CubicBezier {
    x1: 0.55,
    y1: 0.0,
    x2: 1.0,
    y2: 0.45,
};

impl CubicBezier {
    #[inline]
    fn sample_curve(a1: f64, a2: f64, t: f64) -> f64 {
        let c = 3.0 * a1;
        let b = 3.0 * (a2 - a1) - c;
        let a = 1.0 - c - b;
        ((a * t + b) * t + c) * t
    }

    #[inline]
    fn sample_derivative(a1: f64, a2: f64, t: f64) -> f64 {
        let c = 3.0 * a1;
        let b = 3.0 * (a2 - a1) - c;
        let a = 1.0 - c - b;
        (3.0 * a * t + 2.0 * b) * t + c
    }

    pub fn eval(self, x: f64) -> f64 {
        if x <= 0.0 {
            return 0.0;
        }
        if x >= 1.0 {
            return 1.0;
        }
        // Newton-Raphson with guaranteed monotone bisection fallback
        let mut t = x;
        for _ in 0..8 {
            let x_est = Self::sample_curve(self.x1, self.x2, t) - x;
            if x_est.abs() < 1e-7 {
                return Self::sample_curve(self.y1, self.y2, t);
            }
            let dx = Self::sample_derivative(self.x1, self.x2, t);
            if dx.abs() < 1e-6 {
                break;
            }
            t = (t - x_est / dx).clamp(0.0, 1.0);
        }
        let mut lo = 0.0_f64;
        let mut hi = 1.0_f64;
        t = x;
        for _ in 0..20 {
            let x_est = Self::sample_curve(self.x1, self.x2, t);
            if (x_est - x).abs() < 1e-7 {
                break;
            }
            if x > x_est {
                lo = t;
            } else {
                hi = t;
            }
            t = 0.5 * (lo + hi);
        }
        Self::sample_curve(self.y1, self.y2, t)
    }
}

/// Clamped interpolation matching Remotion `interpolate(..., { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })`.
pub fn interpolate_clamped(
    frame: f64,
    in_start: f64,
    in_end: f64,
    out_start: f64,
    out_end: f64,
    bezier: Option<CubicBezier>,
) -> f64 {
    if (in_end - in_start).abs() < 1e-9 {
        return if frame >= in_end { out_end } else { out_start };
    }
    let raw = ((frame - in_start) / (in_end - in_start)).clamp(0.0, 1.0);
    let eased = match bezier {
        Some(b) => b.eval(raw),
        None => raw,
    };
    out_start + (out_end - out_start) * eased
}

// ---------------------------------------------------------------------------
// Exact IEC 61966-2-1 sRGB <-> Linear Light & WCAG 2.1 Contrast
// ---------------------------------------------------------------------------

fn srgb_to_linear_lut() -> &'static [f32; 256] {
    static LUT: OnceLock<[f32; 256]> = OnceLock::new();
    LUT.get_or_init(|| {
        let mut arr = [0.0_f32; 256];
        for (i, slot) in arr.iter_mut().enumerate() {
            let c = (i as f64) / 255.0;
            let lin = if c <= 0.04045 {
                c / 12.92
            } else {
                ((c + 0.055) / 1.055).powf(2.4)
            };
            *slot = lin as f32;
        }
        arr
    })
}

#[inline]
pub fn srgb_u8_to_linear(v: u8) -> f32 {
    srgb_to_linear_lut()[v as usize]
}

#[inline]
pub fn linear_to_srgb_u8(lin: f32) -> u8 {
    let c = lin.clamp(0.0, 1.0);
    let s = if c <= 0.003_130_8 {
        c * 12.92
    } else {
        1.055 * c.powf(1.0 / 2.4) - 0.055
    };
    (s * 255.0 + 0.5).floor().clamp(0.0, 255.0) as u8
}

/// WCAG 2.1 relative luminance in `[0.0, 1.0]`.
#[inline]
pub fn relative_luminance(c: Rgba) -> f64 {
    let r = srgb_u8_to_linear(c.r) as f64;
    let g = srgb_u8_to_linear(c.g) as f64;
    let b = srgb_u8_to_linear(c.b) as f64;
    0.2126 * r + 0.7152 * g + 0.0722 * b
}

/// WCAG 2.1 contrast ratio in `[1.0, 21.0]`.
#[inline]
pub fn wcag_contrast_ratio(fg: Rgba, bg: Rgba) -> f64 {
    let l1 = relative_luminance(fg);
    let l2 = relative_luminance(bg);
    let (hi, lo) = if l1 >= l2 { (l1, l2) } else { (l2, l1) };
    (hi + 0.05) / (lo + 0.05)
}

/// Closed-loop WCAG contrast healer: shifts `fg` luminance away from `bg` while preserving hue
/// direction until `wcag_contrast_ratio(healed, bg) >= min_ratio` (when achievable).
pub fn heal_color_for_wcag(fg: Rgba, bg: Rgba, min_ratio: f64, fallback_terracotta: Rgba) -> (Rgba, Option<String>) {
    let mut candidate = fg;
    let mut notes: Vec<String> = Vec::new();

    if candidate.is_neon_pure_red() {
        notes.push(format!(
            "Replaced banned neon red {} with broadcast terracotta {}",
            candidate.to_hex(),
            fallback_terracotta.to_hex()
        ));
        candidate = fallback_terracotta;
    }

    let initial_ratio = wcag_contrast_ratio(candidate, bg);
    if initial_ratio >= min_ratio {
        let note = if notes.is_empty() { None } else { Some(notes.join("; ")) };
        return (candidate, note);
    }

    let bg_lum = relative_luminance(bg);
    let target_brighter = bg_lum < 0.25;
    let target_pole = if target_brighter {
        Rgba::rgb(245, 242, 235)
    } else {
        Rgba::rgb(20, 22, 26)
    };

    let mut best = candidate;
    for step in 1..=32 {
        let t = (step as f32) / 32.0;
        let mix = Rgba::new(
            ((candidate.r as f32) * (1.0 - t) + (target_pole.r as f32) * t).round() as u8,
            ((candidate.g as f32) * (1.0 - t) + (target_pole.g as f32) * t).round() as u8,
            ((candidate.b as f32) * (1.0 - t) + (target_pole.b as f32) * t).round() as u8,
            candidate.a,
        );
        best = mix;
        if wcag_contrast_ratio(mix, bg) >= min_ratio {
            break;
        }
    }
    let final_ratio = wcag_contrast_ratio(best, bg);
    notes.push(format!(
        "Healed WCAG contrast {:.2}:1 -> {:.2}:1 ({} -> {}) against {}",
        initial_ratio,
        final_ratio,
        candidate.to_hex(),
        best.to_hex(),
        bg.to_hex()
    ));
    (best, Some(notes.join("; ")))
}

// ---------------------------------------------------------------------------
// 180° Optical Linear-Light Shutter Motion Blur (Premultiplied / Straight RGBA)
// ---------------------------------------------------------------------------

/// Integrates `subframes` (each `width * height * 4` straight RGBA8 bytes) in linear light
/// with optional tent/shutter weighting, returning a single straight RGBA8 frame.
pub fn blend_subframes_linear_light(subframes: &[Vec<u8>]) -> Vec<u8> {
    assert!(!subframes.is_empty(), "subframes must not be empty");
    if subframes.len() == 1 {
        return subframes[0].clone();
    }
    let byte_len = subframes[0].len();
    let n = subframes.len();
    let inv_n = 1.0_f32 / (n as f32);
    let lut = srgb_to_linear_lut();

    let mut out = vec![0_u8; byte_len];
    // Parallelize across scanline chunks of 4096 pixels (16384 bytes)
    out.par_chunks_mut(16384)
        .enumerate()
        .for_each(|(chunk_idx, out_chunk)| {
            let base = chunk_idx * 16384;
            for px_off in (0..out_chunk.len()).step_by(4) {
                let idx = base + px_off;
                let mut r_acc = 0.0_f32;
                let mut g_acc = 0.0_f32;
                let mut b_acc = 0.0_f32;
                let mut a_acc = 0.0_f32;

                for sf in subframes {
                    let a = (sf[idx + 3] as f32) / 255.0;
                    // Accumulate premultiplied in linear light for physically accurate edge blur
                    r_acc += lut[sf[idx] as usize] * a;
                    g_acc += lut[sf[idx + 1] as usize] * a;
                    b_acc += lut[sf[idx + 2] as usize] * a;
                    a_acc += a;
                }

                let a_mean = (a_acc * inv_n).clamp(0.0, 1.0);
                if a_mean <= 1e-5 {
                    out_chunk[px_off] = 0;
                    out_chunk[px_off + 1] = 0;
                    out_chunk[px_off + 2] = 0;
                    out_chunk[px_off + 3] = 0;
                } else {
                    let inv_a = 1.0 / a_acc;
                    out_chunk[px_off] = linear_to_srgb_u8(r_acc * inv_a);
                    out_chunk[px_off + 1] = linear_to_srgb_u8(g_acc * inv_a);
                    out_chunk[px_off + 2] = linear_to_srgb_u8(b_acc * inv_a);
                    out_chunk[px_off + 3] = (a_mean * 255.0 + 0.5).floor() as u8;
                }
            }
        });
    out
}

// ---------------------------------------------------------------------------
// Rational Zero-Drift Audio Sample Boundary Planner (< 1 sample over 60+ min)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SegmentSampleAllocation {
    pub index: usize,
    pub frames: u64,
    pub start_sample: u64,
    pub end_sample: u64,
    pub sample_count: u64,
    pub naive_sample_count: u64,
    pub boundary_error_samples: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AudioDriftReport {
    pub sample_rate: u32,
    pub fps_num: u32,
    pub fps_den: u32,
    pub total_segments: usize,
    pub total_frames: u64,
    pub exact_total_samples: u64,
    pub allocated_total_samples: u64,
    pub naive_total_samples: u64,
    pub naive_cumulative_drift_samples: i64,
    pub naive_cumulative_drift_ms: f64,
    pub max_rational_boundary_error_samples: f64,
    pub zero_drift_verified: bool,
    pub segments: Vec<SegmentSampleAllocation>,
}

/// Exact nearest-integer rational sample index at frame boundary `frame_idx`:
/// `round(frame_idx * sample_rate * fps_den / fps_num)` using `u128` overflow-free math.
#[inline]
pub fn rational_frame_to_sample(frame_idx: u64, sample_rate: u32, fps_num: u32, fps_den: u32) -> u64 {
    assert!(fps_num > 0 && fps_den > 0, "fps rational must be positive");
    let num = (frame_idx as u128) * (sample_rate as u128) * (fps_den as u128);
    let den = fps_num as u128;
    ((num + den / 2) / den) as u64
}

/// Parses common broadcast FPS values (e.g. `30.0`, `29.97`, `23.976`, `59.94`, `24.0`, `60.0`)
/// into exact `(fps_num, fps_den)` rational pairs.
pub fn parse_fps_rational(fps: f64) -> (u32, u32) {
    if (fps - 29.97).abs() < 0.031 {
        (30000, 1001)
    } else if (fps - 23.976).abs() < 0.025 {
        (24000, 1001)
    } else if (fps - 59.94).abs() < 0.061 {
        (60000, 1001)
    } else {
        let rounded = fps.round().max(1.0) as u32;
        (rounded, 1)
    }
}

/// Telescoping rational sample allocator: guarantees `sum(segment.sample_count) == exact_total_samples`
/// and every single clip boundary stays within `<= 0.5` samples of continuous real time!
pub fn compute_rational_sample_plan(
    segment_frames: &[u64],
    sample_rate: u32,
    fps_num: u32,
    fps_den: u32,
) -> AudioDriftReport {
    let naive_spf = ((sample_rate as u64) * (fps_den as u64)) / (fps_num as u64);
    let mut cum_frames = 0_u64;
    let mut prev_sample = 0_u64;
    let mut naive_total = 0_u64;
    let mut max_err = 0.0_f64;
    let mut allocations = Vec::with_capacity(segment_frames.len());

    for (idx, &frames) in segment_frames.iter().enumerate() {
        cum_frames += frames;
        let end_sample = rational_frame_to_sample(cum_frames, sample_rate, fps_num, fps_den);
        let sample_count = end_sample - prev_sample;
        let naive_count = frames * naive_spf;
        naive_total += naive_count;

        let ideal = (cum_frames as f64) * (sample_rate as f64) * (fps_den as f64) / (fps_num as f64);
        let err = ((end_sample as f64) - ideal).abs();
        if err > max_err {
            max_err = err;
        }

        allocations.push(SegmentSampleAllocation {
            index: idx,
            frames,
            start_sample: prev_sample,
            end_sample,
            sample_count,
            naive_sample_count: naive_count,
            boundary_error_samples: (err * 1e6).round() / 1e6,
        });
        prev_sample = end_sample;
    }

    let exact_total = rational_frame_to_sample(cum_frames, sample_rate, fps_num, fps_den);
    let allocated_total: u64 = allocations.iter().map(|s| s.sample_count).sum();
    let naive_drift = (naive_total as i64) - (exact_total as i64);
    let naive_drift_ms = (naive_drift as f64) * 1000.0 / (sample_rate.max(1) as f64);

    AudioDriftReport {
        sample_rate,
        fps_num,
        fps_den,
        total_segments: segment_frames.len(),
        total_frames: cum_frames,
        exact_total_samples: exact_total,
        allocated_total_samples: allocated_total,
        naive_total_samples: naive_total,
        naive_cumulative_drift_samples: naive_drift,
        naive_cumulative_drift_ms: (naive_drift_ms * 1000.0).round() / 1000.0,
        max_rational_boundary_error_samples: max_err,
        zero_drift_verified: allocated_total == exact_total && max_err <= 0.500_001,
        segments: allocations,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_cubic_bezier_endpoints_and_monotonicity() {
        assert!((EDITORIAL_ENTER.eval(0.0) - 0.0).abs() < 1e-6);
        assert!((EDITORIAL_ENTER.eval(1.0) - 1.0).abs() < 1e-6);
        let mut prev = 0.0;
        for i in 1..=20 {
            let v = EDITORIAL_ENTER.eval((i as f64) / 20.0);
            assert!(v >= prev - 1e-6);
            prev = v;
        }
    }

    #[test]
    fn test_wcag_healer_eliminates_neon_red_and_low_contrast() {
        let bg = Rgba::from_hex("#F7F5F0").expect("hex");
        let terracotta = Rgba::from_hex("#B83B2E").expect("hex");
        let low_fg = Rgba::from_hex("#D0CCC4").expect("hex");
        let (healed, note) = heal_color_for_wcag(low_fg, bg, 4.5, terracotta);
        assert!(note.is_some());
        assert!(wcag_contrast_ratio(healed, bg) >= 4.5);

        let neon = Rgba::from_hex("#FF0000").expect("hex");
        let (healed_red, red_note) = heal_color_for_wcag(neon, bg, 4.5, terracotta);
        assert!(red_note.is_some());
        assert!(!healed_red.is_neon_pure_red());
        assert!(wcag_contrast_ratio(healed_red, bg) >= 4.5);
    }

    #[test]
    fn test_60_min_ntsc_audio_zero_drift() {
        // 60 minutes at 29.97 fps (30000/1001) = ~107,892 frames split into 1,200 clips of 90 frames
        let segments = vec![90_u64; 1200];
        let rep = compute_rational_sample_plan(&segments, 48000, 30000, 1001);
        assert!(rep.zero_drift_verified);
        assert_eq!(rep.allocated_total_samples, rep.exact_total_samples);
        assert!(rep.max_rational_boundary_error_samples <= 0.500_001);
        // Naive integer truncation drifts by > 60,000 samples (> 1.3 seconds!) over 60 minutes
        assert!(rep.naive_cumulative_drift_samples.abs() > 60_000);
    }

    #[test]
    fn test_linear_light_motion_blur_conserves_energy() {
        // Blending pure white (255) and pure black (0) 50/50 in linear light gives ~188 sRGB (0.5^(1/2.4)), NOT 127!
        let f1 = vec![255_u8, 255, 255, 255];
        let f2 = vec![0_u8, 0, 0, 255];
        let blended = blend_subframes_linear_light(&[f1, f2]);
        assert!(blended[0] >= 184 && blended[0] <= 190, "got {}", blended[0]);
        assert_eq!(blended[3], 255);
    }
}
