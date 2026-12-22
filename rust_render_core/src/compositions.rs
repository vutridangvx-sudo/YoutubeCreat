//! Broadcast Motion-Graphics Compositions (`KineticHeadline`, `MetricCounter`,
//! `EditorialVersus`, `QuoteCard`, `TimelineMilestone`) with Closed-Loop Self-Heal
//! (WCAG 2.1 contrast healing + safe-margin overflow auto-scaling).

use crate::canvas::{ClipBox, FontRole, RenderSurface, TextEngine, TextStyle};
use crate::math::{EDITORIAL_ENTER, Rgba, heal_color_for_wcag, interpolate_clamped};
use crate::theme::{BroadcastPalette, SafeLayout};
use cosmic_text::Align;
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const AVAILABLE_COMPOSITIONS: &[&str] = &[
    "KineticHeadline",
    "MetricCounter",
    "EditorialVersus",
    "QuoteCard",
    "TimelineMilestone",
];

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct SelfHealReport {
    pub enabled: bool,
    pub applied_patches: Vec<String>,
    pub font_scale: f32,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct KineticHeadlineProps {
    #[serde(default = "default_kicker_data")]
    pub kicker: String,
    #[serde(default)]
    pub headline: String,
    #[serde(default)]
    pub subline: String,
    #[serde(default)]
    pub highlight_metric: String,
    #[serde(default = "default_terracotta")]
    pub accent_color: String,
    #[serde(default = "default_theme")]
    pub theme: String,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ComparisonBarItem {
    pub label: String,
    #[serde(default)]
    pub value: f64,
    #[serde(default)]
    pub display_value: Option<String>,
    #[serde(default)]
    pub highlight: bool,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MetricCounterProps {
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub target_value: f64,
    #[serde(default)]
    pub decimals: usize,
    #[serde(default)]
    pub prefix: String,
    #[serde(default)]
    pub suffix: String,
    #[serde(default)]
    pub sublabel: String,
    #[serde(default)]
    pub source_note: String,
    #[serde(default = "default_terracotta")]
    pub accent_color: String,
    #[serde(default = "default_theme")]
    pub theme: String,
    #[serde(default)]
    pub bars: Vec<ComparisonBarItem>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct EditorialVersusProps {
    #[serde(default = "default_kicker_versus")]
    pub kicker: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub left_tag: String,
    #[serde(default)]
    pub left_value: String,
    #[serde(default)]
    pub left_sub: String,
    #[serde(default = "default_teal")]
    pub left_accent: String,
    #[serde(default)]
    pub right_tag: String,
    #[serde(default)]
    pub right_value: String,
    #[serde(default)]
    pub right_sub: String,
    #[serde(default = "default_terracotta")]
    pub right_accent: String,
    #[serde(default)]
    pub takeaway: String,
    #[serde(default)]
    pub source_note: String,
    #[serde(default = "default_theme")]
    pub theme: String,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct QuoteWordTiming {
    pub word: String,
    pub start: f64,
    pub end: f64,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct QuoteCardProps {
    #[serde(default)]
    pub quote: String,
    #[serde(default)]
    pub author: String,
    #[serde(default)]
    pub role: String,
    #[serde(default = "default_ochre")]
    pub accent_color: String,
    #[serde(default = "default_theme")]
    pub theme: String,
    #[serde(default)]
    pub words: Vec<QuoteWordTiming>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MilestoneItem {
    pub year: String,
    pub title: String,
    #[serde(default)]
    pub detail: String,
    #[serde(default)]
    pub highlight: bool,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TimelineMilestoneProps {
    #[serde(default)]
    pub heading: String,
    #[serde(default)]
    pub milestones: Vec<MilestoneItem>,
    #[serde(default = "default_terracotta")]
    pub accent_color: String,
    #[serde(default = "default_theme")]
    pub theme: String,
}

fn default_kicker_data() -> String {
    "PHÂN TÍCH DỮ LIỆU".to_string()
}
fn default_kicker_versus() -> String {
    "ĐỐI CHIẾU THỰC TẾ".to_string()
}
fn default_terracotta() -> String {
    "terracotta".to_string()
}
fn default_ochre() -> String {
    "ochre".to_string()
}
fn default_teal() -> String {
    "teal".to_string()
}
fn default_theme() -> String {
    "editorial_print".to_string()
}

pub enum ParsedComposition {
    KineticHeadline {
        props: KineticHeadlineProps,
        palette: BroadcastPalette,
        hero_accent: Rgba,
        font_scale: f32,
    },
    MetricCounter {
        props: MetricCounterProps,
        palette: BroadcastPalette,
        hero_accent: Rgba,
        font_scale: f32,
    },
    EditorialVersus {
        props: EditorialVersusProps,
        palette: BroadcastPalette,
        left_color: Rgba,
        right_color: Rgba,
        font_scale: f32,
    },
    QuoteCard {
        props: QuoteCardProps,
        palette: BroadcastPalette,
        hero_accent: Rgba,
        font_scale: f32,
    },
    TimelineMilestone {
        props: TimelineMilestoneProps,
        palette: BroadcastPalette,
        hero_accent: Rgba,
        font_scale: f32,
    },
}

fn localized_default_masthead<'a>(vi: &'a str, ja: &'a str, ko: &'a str, sample_text: &str) -> &'a str {
    let mut has_hangul = false;
    let mut has_ja = false;
    for ch in sample_text.chars() {
        let u = ch as u32;
        if (0xAC00..=0xD7AF).contains(&u) || (0x1100..=0x11FF).contains(&u) {
            has_hangul = true;
            break;
        }
        if (0x3040..=0x30FF).contains(&u) || (0x4E00..=0x9FFF).contains(&u) {
            has_ja = true;
        }
    }
    if has_hangul {
        ko
    } else if has_ja {
        ja
    } else {
        vi
    }
}

/// Formats numbers in Vietnamese/European editorial notation (`500.000,5`).
pub fn format_vi_number(val: f64, decimals: usize) -> String {
    let neg = val < 0.0;
    let abs_v = val.abs();
    let formatted = format!("{:.prec$}", abs_v, prec = decimals);
    let mut parts = formatted.split('.');
    let int_part = parts.next().unwrap_or("0");
    let dec_part = parts.next();

    let bytes = int_part.as_bytes();
    let mut grouped = String::with_capacity(bytes.len() + bytes.len() / 3);
    for (i, &ch) in bytes.iter().enumerate() {
        if i > 0 && (bytes.len() - i) % 3 == 0 {
            grouped.push('.');
        }
        grouped.push(ch as char);
    }
    let mut res = if neg && grouped != "0" {
        format!("-{grouped}")
    } else {
        grouped
    };
    if let Some(d) = dec_part
        && decimals > 0 {
            res.push(',');
            res.push_str(d);
        }
    res
}

impl ParsedComposition {
    pub fn palette(&self) -> &BroadcastPalette {
        match self {
            Self::KineticHeadline { palette, .. }
            | Self::MetricCounter { palette, .. }
            | Self::EditorialVersus { palette, .. }
            | Self::QuoteCard { palette, .. }
            | Self::TimelineMilestone { palette, .. } => palette,
        }
    }

    pub fn parse_and_heal(
        composition: &str,
        raw_props: &Value,
        width: u32,
        height: u32,
        transparent_override: bool,
        self_heal: bool,
        text_engine: &mut TextEngine,
    ) -> Result<(Self, SelfHealReport), String> {
        let layout = SafeLayout::for_canvas(width, height);
        let mut heal_report = SelfHealReport {
            enabled: self_heal,
            applied_patches: Vec::new(),
            font_scale: 1.0,
        };

        let resolve_palette = |theme_str: &str| -> BroadcastPalette {
            if transparent_override {
                BroadcastPalette::from_name(Some("transparent_overlay"))
            } else {
                BroadcastPalette::from_name(Some(theme_str))
            }
        };

        let bg_for_contrast = |pal: &BroadcastPalette| -> Rgba {
            if pal.is_transparent {
                Rgba::rgb(0x14, 0x14, 0x13)
            } else {
                pal.bg
            }
        };

        match composition.trim() {
            "KineticHeadline" => {
                let props: KineticHeadlineProps = serde_json::from_value(raw_props.clone())
                    .map_err(|e| format!("Invalid KineticHeadline props: {e}"))?;
                let palette = resolve_palette(&props.theme);
                let mut hero_accent = if self_heal {
                    palette.resolve_accent_raw(Some(&props.accent_color))
                } else {
                    palette.resolve_accent(Some(&props.accent_color))
                };
                if self_heal {
                    let (h_col, note) = heal_color_for_wcag(
                        hero_accent,
                        bg_for_contrast(&palette),
                        3.4,
                        palette.terracotta,
                    );
                    hero_accent = h_col;
                    if let Some(n) = note {
                        heal_report.applied_patches.push(n);
                    }
                }

                let pad_left = (if layout.is_vertical { 42.0 } else { 50.0 }) * layout.scale;
                let max_w = (layout.content_width - pad_left).min(if layout.is_vertical {
                    layout.content_width
                } else {
                    1380.0 * layout.scale
                });

                let mut font_scale = 1.0_f32;
                if self_heal {
                    for attempt in 0..6 {
                        let s = layout.scale * font_scale;
                        let h_sz = (if layout.is_vertical { 66.0 } else { 70.0 }) * s;
                        let m_sz = (if layout.is_vertical { 128.0 } else { 132.0 }) * s;
                        let sub_sz = (if layout.is_vertical { 34.0 } else { 30.0 }) * s;

                        let h_box = RenderSurface::measure_text(
                            text_engine,
                            &props.headline,
                            max_w,
                            TextStyle {
                                role: FontRole::Sans,
                                size_px: h_sz,
                                line_height_px: h_sz * 1.16,
                                weight: 900,
                                color: palette.ink,
                                align: None,
                            },
                        );
                        let sub_box = RenderSurface::measure_text(
                            text_engine,
                            &props.subline,
                            max_w,
                            TextStyle {
                                role: FontRole::Sans,
                                size_px: sub_sz,
                                line_height_px: sub_sz * 1.38,
                                weight: 500,
                                color: palette.muted,
                                align: None,
                            },
                        );
                        let mut est_h = 36.0 * s + h_box.height + 28.0 * s + sub_box.height;
                        if !props.highlight_metric.trim().is_empty() {
                            est_h += m_sz * 1.14 + 24.0 * s;
                        }
                        if est_h <= layout.content_height * 0.94 || attempt == 5 {
                            break;
                        }
                        font_scale *= 0.90;
                    }
                    if font_scale < 0.999 {
                        heal_report.font_scale = font_scale;
                        heal_report.applied_patches.push(format!(
                            "Auto-scaled KineticHeadline typography to {:.0}% to respect 5% safe-margin & subtitle rail",
                            font_scale * 100.0
                        ));
                    }
                }

                Ok((
                    Self::KineticHeadline {
                        props,
                        palette,
                        hero_accent,
                        font_scale,
                    },
                    heal_report,
                ))
            }
            "MetricCounter" => {
                let props: MetricCounterProps = serde_json::from_value(raw_props.clone())
                    .map_err(|e| format!("Invalid MetricCounter props: {e}"))?;
                let palette = resolve_palette(&props.theme);
                let mut hero_accent = if self_heal {
                    palette.resolve_accent_raw(Some(&props.accent_color))
                } else {
                    palette.resolve_accent(Some(&props.accent_color))
                };
                if self_heal {
                    let (h_col, note) = heal_color_for_wcag(
                        hero_accent,
                        bg_for_contrast(&palette),
                        3.4,
                        palette.terracotta,
                    );
                    hero_accent = h_col;
                    if let Some(n) = note {
                        heal_report.applied_patches.push(n);
                    }
                }
                let mut font_scale = 1.0_f32;
                if self_heal && props.bars.len() >= 3 && layout.is_vertical {
                    font_scale = 0.92;
                    heal_report.font_scale = font_scale;
                }
                Ok((
                    Self::MetricCounter {
                        props,
                        palette,
                        hero_accent,
                        font_scale,
                    },
                    heal_report,
                ))
            }
            "EditorialVersus" => {
                let props: EditorialVersusProps = serde_json::from_value(raw_props.clone())
                    .map_err(|e| format!("Invalid EditorialVersus props: {e}"))?;
                let palette = resolve_palette(&props.theme);
                let mut left_color = if self_heal {
                    palette.resolve_accent_raw(Some(&props.left_accent))
                } else {
                    palette.resolve_accent(Some(&props.left_accent))
                };
                let mut right_color = if self_heal {
                    palette.resolve_accent_raw(Some(&props.right_accent))
                } else {
                    palette.resolve_accent(Some(&props.right_accent))
                };
                if self_heal {
                    let panel_bg = if palette.is_transparent {
                        Rgba::rgb(0x14, 0x14, 0x13)
                    } else {
                        palette.bg_subtle
                    };
                    let (lc, ln) = heal_color_for_wcag(left_color, panel_bg, 3.4, palette.teal);
                    let (rc, rn) = heal_color_for_wcag(right_color, panel_bg, 3.4, palette.terracotta);
                    left_color = lc;
                    right_color = rc;
                    if let Some(n) = ln {
                        heal_report.applied_patches.push(n);
                    }
                    if let Some(n) = rn {
                        heal_report.applied_patches.push(n);
                    }
                }
                Ok((
                    Self::EditorialVersus {
                        props,
                        palette,
                        left_color,
                        right_color,
                        font_scale: 1.0,
                    },
                    heal_report,
                ))
            }
            "QuoteCard" => {
                let props: QuoteCardProps = serde_json::from_value(raw_props.clone())
                    .map_err(|e| format!("Invalid QuoteCard props: {e}"))?;
                let palette = resolve_palette(&props.theme);
                let mut hero_accent = if self_heal {
                    palette.resolve_accent_raw(Some(&props.accent_color))
                } else {
                    palette.resolve_accent(Some(&props.accent_color))
                };
                if self_heal {
                    let (h_col, note) = heal_color_for_wcag(
                        hero_accent,
                        bg_for_contrast(&palette),
                        3.4,
                        palette.ochre,
                    );
                    hero_accent = h_col;
                    if let Some(n) = note {
                        heal_report.applied_patches.push(n);
                    }
                }
                let mut font_scale = 1.0_f32;
                if self_heal {
                    let max_w = layout.content_width - 56.0 * layout.scale;
                    for attempt in 0..6 {
                        let q_sz = (if layout.is_vertical { 50.0 } else { 52.0 }) * layout.scale * font_scale;
                        let q_box = RenderSurface::measure_text(
                            text_engine,
                            &props.quote,
                            max_w,
                            TextStyle {
                                role: FontRole::Sans,
                                size_px: q_sz,
                                line_height_px: q_sz * 1.32,
                                weight: 800,
                                color: palette.ink,
                                align: None,
                            },
                        );
                        let est_h = q_box.height + 170.0 * layout.scale * font_scale;
                        if est_h <= layout.content_height * 0.92 || attempt == 5 {
                            break;
                        }
                        font_scale *= 0.90;
                    }
                    if font_scale < 0.999 {
                        heal_report.font_scale = font_scale;
                        heal_report.applied_patches.push(format!(
                            "Auto-scaled QuoteCard typography to {:.0}% to prevent safe-zone overflow",
                            font_scale * 100.0
                        ));
                    }
                }
                Ok((
                    Self::QuoteCard {
                        props,
                        palette,
                        hero_accent,
                        font_scale,
                    },
                    heal_report,
                ))
            }
            "TimelineMilestone" => {
                let props: TimelineMilestoneProps = serde_json::from_value(raw_props.clone())
                    .map_err(|e| format!("Invalid TimelineMilestone props: {e}"))?;
                let palette = resolve_palette(&props.theme);
                let mut hero_accent = if self_heal {
                    palette.resolve_accent_raw(Some(&props.accent_color))
                } else {
                    palette.resolve_accent(Some(&props.accent_color))
                };
                if self_heal {
                    let (h_col, note) = heal_color_for_wcag(
                        hero_accent,
                        bg_for_contrast(&palette),
                        3.4,
                        palette.terracotta,
                    );
                    hero_accent = h_col;
                    if let Some(n) = note {
                        heal_report.applied_patches.push(n);
                    }
                }
                Ok((
                    Self::TimelineMilestone {
                        props,
                        palette,
                        hero_accent,
                        font_scale: 1.0,
                    },
                    heal_report,
                ))
            }
            other => Err(format!(
                "Unsupported composition '{other}'. Available: {}",
                AVAILABLE_COMPOSITIONS.join(", ")
            )),
        }
    }

    /// Renders the composition at continuous fractional `frame` (supporting sub-frame sampling for 180° motion blur).
    pub fn render_at_frame(
        &self,
        surface: &mut RenderSurface,
        text_engine: &mut TextEngine,
        frame: f64,
        fps: f64,
        duration_in_frames: u32,
        frame_seed: u32,
    ) -> Vec<u8> {
        let layout = SafeLayout::for_canvas(surface.width(), surface.height());

        match self {
            Self::KineticHeadline {
                props,
                palette,
                hero_accent,
                font_scale,
            } => {
                let masthead = if props.kicker.trim().is_empty() {
                    localized_default_masthead("PHÂN TÍCH DỮ LIỆU", "データ分析", "데이터 분석", &props.headline)
                } else {
                    props.kicker.as_str()
                };
                let (c_op, c_ty) = surface.draw_editorial_canvas_base(
                    text_engine,
                    palette,
                    &layout,
                    masthead,
                    "",
                    *hero_accent,
                    frame,
                    fps,
                    duration_in_frames,
                );
                let s = layout.scale * (*font_scale);
                let gap = (if layout.is_vertical { 26.0 } else { 22.0 }) * s;
                let pad_left = (if layout.is_vertical { 36.0 } else { 44.0 }) * s;
                let border_w = (6.0 * layout.scale).max(2.0);
                let max_text_w = (layout.content_width - pad_left - border_w).min(
                    if layout.is_vertical {
                        layout.content_width
                    } else {
                        1380.0 * layout.scale
                    },
                );

                // Measure total block height to center vertically in Safe-Zone Stage
                let kicker_sz = (if layout.is_vertical { 24.0 } else { 20.0 }) * s;
                let metric_sz = (if layout.is_vertical { 128.0 } else { 132.0 }) * s;
                let head_sz = (if layout.is_vertical { 66.0 } else { 70.0 }) * s;
                let sub_sz = (if layout.is_vertical { 34.0 } else { 30.0 }) * s;

                let kicker_style = TextStyle {
                    role: FontRole::Mono,
                    size_px: kicker_sz,
                    line_height_px: kicker_sz * 1.25,
                    weight: 700,
                    color: hero_accent.with_opacity(c_op),
                    align: None,
                };
                let metric_style = TextStyle {
                    role: FontRole::Sans,
                    size_px: metric_sz,
                    line_height_px: metric_sz * 1.08,
                    weight: 900,
                    color: hero_accent.with_opacity(c_op),
                    align: None,
                };
                let head_style = TextStyle {
                    role: FontRole::Sans,
                    size_px: head_sz,
                    line_height_px: head_sz * 1.16,
                    weight: 900,
                    color: palette.ink.with_opacity(c_op),
                    align: None,
                };
                let sub_style = TextStyle {
                    role: FontRole::Sans,
                    size_px: sub_sz,
                    line_height_px: sub_sz * 1.38,
                    weight: 500,
                    color: palette.muted.with_opacity(c_op),
                    align: None,
                };

                let kicker_upper = props.kicker.to_uppercase();
                let k_box = RenderSurface::measure_text(text_engine, &kicker_upper, max_text_w, kicker_style);
                let m_box = if !props.highlight_metric.trim().is_empty() {
                    RenderSurface::measure_text(text_engine, &props.highlight_metric, max_text_w, metric_style)
                } else {
                    Default::default()
                };
                let h_box = RenderSurface::measure_text(text_engine, &props.headline, max_text_w, head_style);
                let s_box = if !props.subline.trim().is_empty() {
                    RenderSurface::measure_text(
                        text_engine,
                        &props.subline,
                        max_text_w.min(1140.0 * layout.scale),
                        sub_style,
                    )
                } else {
                    Default::default()
                };

                let mut total_h = k_box.height + gap + h_box.height + gap + 4.0 * s;
                if m_box.height > 0.0 {
                    total_h += m_box.height + gap;
                }
                if s_box.height > 0.0 {
                    total_h += s_box.height + gap;
                }

                let start_y = layout.padding_top
                    + ((layout.content_height - total_h) * 0.5).max(0.0)
                    + c_ty;
                let base_x = layout.padding_x;
                let text_x = base_x + border_w + pad_left;

                if palette.is_transparent {
                    surface.fill_rounded_rect(
                        base_x - 20.0 * s,
                        start_y - 24.0 * s,
                        max_text_w + pad_left + border_w + 48.0 * s,
                        total_h + 48.0 * s,
                        4.0 * s,
                        palette.bg_subtle.with_opacity(c_op),
                    );
                }

                // Left 6px hero accent bar
                surface.fill_rect(base_x, start_y, border_w, total_h, hero_accent.with_opacity(c_op));

                // Keyframe timings matching KineticHeadline.tsx
                let kicker_enter =
                    interpolate_clamped(frame, 0.0, (0.32 * fps).round(), 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                let metric_enter = interpolate_clamped(
                    frame,
                    (0.10 * fps).round(),
                    (0.48 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;
                let head_enter = interpolate_clamped(
                    frame,
                    (0.18 * fps).round(),
                    (0.56 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;
                let rule_w = interpolate_clamped(
                    frame,
                    (0.24 * fps).round(),
                    (0.66 * fps).round(),
                    0.0,
                    if layout.is_vertical { 180.0 } else { 220.0 },
                    Some(EDITORIAL_ENTER),
                ) as f32
                    * layout.scale;
                let sub_enter = interpolate_clamped(
                    frame,
                    (0.32 * fps).round(),
                    (0.68 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;

                let mut cur_y = start_y;

                // 1. Kicker (masked waterfall)
                if kicker_enter > 0.02 && k_box.height > 0.0 {
                    let clip = ClipBox {
                        x: (text_x - 4.0) as i32,
                        y: (cur_y - 6.0 * s) as i32,
                        w: (max_text_w + 16.0) as i32,
                        h: (k_box.height + 12.0 * s) as i32,
                    };
                    let dy = (1.0 - kicker_enter) * (k_box.height + 8.0 * s);
                    surface.draw_text(
                        text_engine,
                        &kicker_upper,
                        text_x,
                        cur_y + dy,
                        max_text_w,
                        kicker_style,
                        Some(clip),
                    );
                }
                cur_y += k_box.height + gap;

                // 2. Highlight Metric (masked waterfall)
                if m_box.height > 0.0 {
                    if metric_enter > 0.02 {
                        let clip = ClipBox {
                            x: (text_x - 4.0) as i32,
                            y: (cur_y - 10.0 * s) as i32,
                            w: (max_text_w + 24.0) as i32,
                            h: (m_box.height + 20.0 * s) as i32,
                        };
                        let dy = (1.0 - metric_enter) * (m_box.height + 10.0 * s);
                        surface.draw_text(
                            text_engine,
                            &props.highlight_metric,
                            text_x,
                            cur_y + dy,
                            max_text_w,
                            metric_style,
                            Some(clip),
                        );
                    }
                    cur_y += m_box.height + gap;
                }

                // 3. Headline (masked waterfall with extra top headroom for Vietnamese stacked diacritics)
                if head_enter > 0.02 && h_box.height > 0.0 {
                    let clip = ClipBox {
                        x: (text_x - 4.0) as i32,
                        y: (cur_y - 14.0 * s) as i32,
                        w: (max_text_w + 20.0) as i32,
                        h: (h_box.height + 26.0 * s) as i32,
                    };
                    let dy = (1.0 - head_enter) * (h_box.height + 12.0 * s);
                    surface.draw_text(
                        text_engine,
                        &props.headline,
                        text_x,
                        cur_y + dy,
                        max_text_w,
                        head_style,
                        Some(clip),
                    );
                }
                cur_y += h_box.height + gap;

                // 4. Crisp Horizontal Rule
                surface.fill_rect(
                    text_x,
                    cur_y,
                    rule_w,
                    (4.0 * layout.scale).max(2.0),
                    palette.hairline.with_opacity(c_op),
                );
                cur_y += 4.0 * s + gap;

                // 5. Subline
                if s_box.height > 0.0 && sub_enter > 0.01 {
                    let dy = (1.0 - sub_enter) * 16.0 * s;
                    let mut st = sub_style;
                    st.color = palette.muted.with_opacity(c_op * sub_enter);
                    surface.draw_text(
                        text_engine,
                        &props.subline,
                        text_x,
                        cur_y + dy,
                        max_text_w.min(1140.0 * layout.scale),
                        st,
                        None,
                    );
                }
            }

            Self::MetricCounter {
                props,
                palette,
                hero_accent,
                font_scale,
            } => {
                let masthead = localized_default_masthead(
                    "SỐ LIỆU THỰC CHỨNG",
                    "データ検証",
                    "데이터 검증",
                    &format!("{} {}", props.label, props.sublabel),
                );
                let (c_op, c_ty) = surface.draw_editorial_canvas_base(
                    text_engine,
                    palette,
                    &layout,
                    masthead,
                    "",
                    *hero_accent,
                    frame,
                    fps,
                    duration_in_frames,
                );
                let s = layout.scale * (*font_scale);
                let gap = (if layout.is_vertical { 24.0 } else { 20.0 }) * s;
                let max_w = layout.content_width;

                let label_enter =
                    interpolate_clamped(frame, 0.0, (0.36 * fps).round(), 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                let count_prog = interpolate_clamped(
                    frame,
                    (0.10 * fps).round(),
                    (0.85 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                );
                let sub_enter = interpolate_clamped(
                    frame,
                    (0.26 * fps).round(),
                    (0.62 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;

                let current_val = props.target_value * count_prog;
                let hero_str = format!(
                    "{}{}{}",
                    props.prefix,
                    format_vi_number(current_val, props.decimals),
                    props.suffix
                );

                let lbl_sz = (if layout.is_vertical { 24.0 } else { 20.0 }) * s;
                let val_sz = (if layout.is_vertical { 122.0 } else { 116.0 }) * s;
                let sub_sz = (if layout.is_vertical { 34.0 } else { 30.0 }) * s;

                let lbl_upper = props.label.to_uppercase();
                let lbl_style = TextStyle {
                    role: FontRole::Mono,
                    size_px: lbl_sz,
                    line_height_px: lbl_sz * 1.25,
                    weight: 700,
                    color: palette.muted.with_opacity(c_op),
                    align: None,
                };
                let val_style = TextStyle {
                    role: FontRole::Sans,
                    size_px: val_sz,
                    line_height_px: val_sz * 1.08,
                    weight: 900,
                    color: hero_accent.with_opacity(c_op),
                    align: None,
                };
                let sub_style = TextStyle {
                    role: FontRole::Sans,
                    size_px: sub_sz,
                    line_height_px: sub_sz * 1.32,
                    weight: 600,
                    color: palette.ink.with_opacity(c_op * sub_enter),
                    align: None,
                };

                let l_box = RenderSurface::measure_text(text_engine, &lbl_upper, max_w, lbl_style);
                let v_box = RenderSurface::measure_text(text_engine, &hero_str, max_w, val_style);
                let sub_w = if layout.is_vertical { max_w } else { max_w * 0.82 };
                let s_box = if !props.sublabel.trim().is_empty() {
                    RenderSurface::measure_text(text_engine, &props.sublabel, sub_w, sub_style)
                } else {
                    Default::default()
                };

                let visible_bars = &props.bars[..props.bars.len().min(4)];
                let bars_h = if visible_bars.is_empty() {
                    0.0
                } else {
                    (visible_bars.len() as f32) * 68.0 * s + 32.0 * s
                };
                let src_h = if props.source_note.trim().is_empty() {
                    0.0
                } else {
                    44.0 * s
                };
                let total_h = 26.0 * s + l_box.height + gap + v_box.height + gap + s_box.height + bars_h + src_h;
                let mut cur_y = layout.padding_top
                    + ((layout.content_height - total_h) * 0.5).max(0.0)
                    + c_ty;
                let x = layout.padding_x;

                if palette.is_transparent {
                    surface.fill_rounded_rect(
                        x - 20.0 * s,
                        cur_y - 20.0 * s,
                        max_w + 40.0 * s,
                        total_h + 40.0 * s,
                        4.0 * s,
                        palette.bg_subtle.with_opacity(c_op),
                    );
                }

                // Top 3px solid rule
                surface.fill_rect(x, cur_y, max_w, (3.0 * layout.scale).max(2.0), palette.ink.with_opacity(c_op));
                cur_y += (if layout.is_vertical { 28.0 } else { 22.0 }) * s;

                // Label
                if label_enter > 0.02 && l_box.height > 0.0 {
                    let clip = ClipBox {
                        x: (x - 4.0) as i32,
                        y: (cur_y - 6.0 * s) as i32,
                        w: (max_w + 16.0) as i32,
                        h: (l_box.height + 12.0 * s) as i32,
                    };
                    let dy = (1.0 - label_enter) * (l_box.height + 6.0 * s);
                    surface.draw_text(text_engine, &lbl_upper, x, cur_y + dy, max_w, lbl_style, Some(clip));
                }
                cur_y += l_box.height + gap;

                // Hero value
                if count_prog > 0.01 {
                    let dy = ((1.0 - count_prog) as f32) * 18.0 * s;
                    surface.draw_text(text_engine, &hero_str, x, cur_y + dy, max_w, val_style, None);
                }
                cur_y += v_box.height + gap;

                // Sublabel
                if s_box.height > 0.0 && sub_enter > 0.01 {
                    let dy = (1.0 - sub_enter) * 14.0 * s;
                    surface.draw_text(text_engine, &props.sublabel, x, cur_y + dy, sub_w, sub_style, None);
                    cur_y += s_box.height + gap;
                }

                // Comparison Horizontal Bars (Strict Chart Grammar: zero-baseline bars)
                if !visible_bars.is_empty() {
                    surface.fill_rect(x, cur_y, max_w, 1.0, palette.hairline.with_opacity(c_op));
                    cur_y += 22.0 * s;
                    let max_bar = visible_bars
                        .iter()
                        .map(|b| b.value)
                        .fold(1.0_f64, f64::max)
                        .max(1e-6);

                    let bar_txt_sz = (if layout.is_vertical { 26.0 } else { 22.0 }) * s;
                    let bar_h = (if layout.is_vertical { 20.0 } else { 18.0 }) * s;

                    for (idx, bar) in visible_bars.iter().enumerate() {
                        let b_start = ((0.36 + (idx as f64) * 0.14) * fps).round();
                        let b_end = b_start + (0.45 * fps).round();
                        let b_fill =
                            interpolate_clamped(frame, b_start, b_end, 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                        if b_fill > 0.02 {
                            let b_op = c_op * b_fill;
                            let left_st = TextStyle {
                                role: FontRole::Sans,
                                size_px: bar_txt_sz,
                                line_height_px: bar_txt_sz * 1.25,
                                weight: if bar.highlight { 800 } else { 600 },
                                color: (if bar.highlight { palette.ink } else { palette.muted }).with_opacity(b_op),
                                align: Some(Align::Left),
                            };
                            let right_st = TextStyle {
                                role: FontRole::Mono,
                                size_px: bar_txt_sz,
                                line_height_px: bar_txt_sz * 1.25,
                                weight: 700,
                                color: (if bar.highlight { *hero_accent } else { palette.ink }).with_opacity(b_op),
                                align: Some(Align::Right),
                            };
                            let disp = bar
                                .display_value
                                .clone()
                                .unwrap_or_else(|| format_vi_number(bar.value, props.decimals));
                            let row_box = surface.draw_text(text_engine, &bar.label, x, cur_y, max_w * 0.72, left_st, None);
                            surface.draw_text(text_engine, &disp, x, cur_y, max_w, right_st, None);
                            cur_y += row_box.height.max(bar_txt_sz * 1.25) + 10.0 * s;

                            // Track + active bar
                            surface.fill_rounded_rect(
                                x,
                                cur_y,
                                max_w,
                                bar_h,
                                2.0,
                                palette.bg_subtle.with_opacity(c_op),
                            );
                            let pct = ((bar.value / max_bar) * 100.0).clamp(4.0, 100.0) as f32 / 100.0 * b_fill;
                            let bar_col = if bar.highlight { *hero_accent } else { palette.cobalt };
                            surface.fill_rounded_rect(
                                x,
                                cur_y,
                                max_w * pct,
                                bar_h,
                                2.0,
                                bar_col.with_opacity(c_op),
                            );
                            cur_y += bar_h + 18.0 * s;
                        }
                    }
                }

                // Source note
                if !props.source_note.trim().is_empty() && sub_enter > 0.01 {
                    surface.fill_rect(x, cur_y, max_w, 1.0, palette.hairline.with_opacity(c_op * sub_enter));
                    cur_y += 14.0 * s;
                    let src_sz = (if layout.is_vertical { 20.0 } else { 17.0 }) * s;
                    surface.draw_text(
                        text_engine,
                        &props.source_note,
                        x,
                        cur_y,
                        max_w,
                        TextStyle {
                            role: FontRole::Mono,
                            size_px: src_sz,
                            line_height_px: src_sz * 1.25,
                            weight: 500,
                            color: palette.muted.with_opacity(c_op * sub_enter),
                            align: None,
                        },
                        None,
                    );
                }
            }

            Self::EditorialVersus {
                props,
                palette,
                left_color,
                right_color,
                font_scale,
            } => {
                let (c_op, c_ty) = surface.draw_editorial_canvas_base(
                    text_engine,
                    palette,
                    &layout,
                    &props.kicker,
                    "",
                    *right_color,
                    frame,
                    fps,
                    duration_in_frames,
                );
                let s = layout.scale * (*font_scale);
                let x = layout.padding_x;
                let max_w = layout.content_width;

                let title_enter =
                    interpolate_clamped(frame, 0.0, (0.36 * fps).round(), 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                let left_enter = interpolate_clamped(
                    frame,
                    (0.14 * fps).round(),
                    (0.50 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;
                let right_enter = interpolate_clamped(
                    frame,
                    (0.45 * fps).round(),
                    (0.82 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;
                let takeaway_enter = interpolate_clamped(
                    frame,
                    (0.75 * fps).round(),
                    (1.10 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;

                let title_sz = (if layout.is_vertical { 50.0 } else { 52.0 }) * s;
                let title_st = TextStyle {
                    role: FontRole::Sans,
                    size_px: title_sz,
                    line_height_px: title_sz * 1.16,
                    weight: 900,
                    color: palette.ink.with_opacity(c_op),
                    align: None,
                };
                let t_box = RenderSurface::measure_text(text_engine, &props.title, max_w, title_st);

                let mut cur_y = layout.padding_top + 20.0 * s + c_ty;
                surface.fill_rect(x, cur_y, max_w, (3.0 * s).max(2.0), palette.ink.with_opacity(c_op));
                cur_y += 22.0 * s;

                if title_enter > 0.02 && t_box.height > 0.0 {
                    let clip = ClipBox {
                        x: (x - 4.0) as i32,
                        y: (cur_y - 12.0 * s) as i32,
                        w: (max_w + 16.0) as i32,
                        h: (t_box.height + 24.0 * s) as i32,
                    };
                    let dy = (1.0 - title_enter) * (t_box.height + 10.0 * s);
                    surface.draw_text(text_engine, &props.title, x, cur_y + dy, max_w, title_st, Some(clip));
                }
                cur_y += t_box.height + 26.0 * s;

                let draw_versus_card = |surf: &mut RenderSurface,
                                        te: &mut TextEngine,
                                        cx: f32,
                                        cy: f32,
                                        cw: f32,
                                        tag: &str,
                                        val: &str,
                                        sub: &str,
                                        accent: Rgba,
                                        prog: f32|
                 -> f32 {
                    let pad_x = 30.0 * s;
                    let pad_y = 28.0 * s;
                    let inner_w = (cw - 2.0 * pad_x).max(40.0);
                    let tag_sz = (if layout.is_vertical { 22.0 } else { 19.0 }) * s;
                    let val_sz = (if layout.is_vertical { 62.0 } else { 58.0 }) * s;
                    let sub_sz = (if layout.is_vertical { 28.0 } else { 24.0 }) * s;

                    let op = c_op * prog;
                    let tag_st = TextStyle {
                        role: FontRole::Mono,
                        size_px: tag_sz,
                        line_height_px: tag_sz * 1.25,
                        weight: 700,
                        color: palette.muted.with_opacity(op),
                        align: None,
                    };
                    let val_st = TextStyle {
                        role: FontRole::Sans,
                        size_px: val_sz,
                        line_height_px: val_sz * 1.18,
                        weight: 900,
                        color: accent.with_opacity(op),
                        align: None,
                    };
                    let sub_st = TextStyle {
                        role: FontRole::Sans,
                        size_px: sub_sz,
                        line_height_px: sub_sz * 1.32,
                        weight: 500,
                        color: palette.ink.with_opacity(op),
                        align: None,
                    };

                    let tag_up = tag.to_uppercase();
                    let b1 = RenderSurface::measure_text(te, &tag_up, inner_w, tag_st);
                    let b2 = RenderSurface::measure_text(te, val, inner_w, val_st);
                    let b3 = RenderSurface::measure_text(te, sub, inner_w, sub_st);
                    let card_h = pad_y * 2.0
                        + b1.height
                        + 14.0 * s
                        + b2.height
                        + if b3.height > 0.0 { 14.0 * s + b3.height } else { 0.0 };

                    if prog > 0.01 {
                        let dy = (1.0 - prog) * 20.0 * s;
                        let ry = cy + dy;
                        surf.fill_rect(cx, ry, cw, card_h, palette.bg_subtle.with_opacity(op));
                        let hl = palette.hairline.with_opacity(op);
                        surf.stroke_rect_borders(
                            cx,
                            ry,
                            cw,
                            card_h,
                            Some((1.0, hl)),
                            Some((1.0, hl)),
                            Some((1.0, hl)),
                            Some(((5.0 * s).max(3.0), accent.with_opacity(op))),
                        );
                        let mut ty = ry + pad_y;
                        surf.draw_text(te, &tag_up, cx + pad_x, ty, inner_w, tag_st, None);
                        ty += b1.height + 14.0 * s;
                        surf.draw_text(te, val, cx + pad_x, ty, inner_w, val_st, None);
                        ty += b2.height + 14.0 * s;
                        if b3.height > 0.0 {
                            surf.draw_text(te, sub, cx + pad_x, ty, inner_w, sub_st, None);
                        }
                    }
                    card_h
                };

                if layout.is_vertical {
                    let h1 = draw_versus_card(
                        surface,
                        text_engine,
                        x,
                        cur_y,
                        max_w,
                        &props.left_tag,
                        &props.left_value,
                        &props.left_sub,
                        *left_color,
                        left_enter,
                    );
                    cur_y += h1 + 18.0 * s;
                    // VS divider
                    let vs_op = c_op * right_enter;
                    surface.fill_rect(x, cur_y + 14.0 * s, max_w * 0.43, 1.0, palette.hairline.with_opacity(vs_op));
                    surface.fill_rect(
                        x + max_w * 0.57,
                        cur_y + 14.0 * s,
                        max_w * 0.43,
                        1.0,
                        palette.hairline.with_opacity(vs_op),
                    );
                    surface.draw_text(
                        text_engine,
                        "VS",
                        x,
                        cur_y,
                        max_w,
                        TextStyle {
                            role: FontRole::Mono,
                            size_px: 20.0 * s,
                            line_height_px: 26.0 * s,
                            weight: 700,
                            color: palette.muted.with_opacity(vs_op),
                            align: Some(Align::Center),
                        },
                        None,
                    );
                    cur_y += 42.0 * s;
                    let h2 = draw_versus_card(
                        surface,
                        text_engine,
                        x,
                        cur_y,
                        max_w,
                        &props.right_tag,
                        &props.right_value,
                        &props.right_sub,
                        *right_color,
                        right_enter,
                    );
                    cur_y += h2 + 24.0 * s;
                } else {
                    let mid_w = 72.0 * s;
                    let col_w = (max_w - mid_w) * 0.5;
                    let h1 = draw_versus_card(
                        surface,
                        text_engine,
                        x,
                        cur_y,
                        col_w,
                        &props.left_tag,
                        &props.left_value,
                        &props.left_sub,
                        *left_color,
                        left_enter,
                    );
                    let h2 = draw_versus_card(
                        surface,
                        text_engine,
                        x + col_w + mid_w,
                        cur_y,
                        col_w,
                        &props.right_tag,
                        &props.right_value,
                        &props.right_sub,
                        *right_color,
                        right_enter,
                    );
                    let max_card_h = h1.max(h2);
                    surface.draw_text(
                        text_engine,
                        "VS",
                        x + col_w,
                        cur_y + max_card_h * 0.45,
                        mid_w,
                        TextStyle {
                            role: FontRole::Mono,
                            size_px: 20.0 * s,
                            line_height_px: 26.0 * s,
                            weight: 700,
                            color: palette.muted.with_opacity(c_op * right_enter),
                            align: Some(Align::Center),
                        },
                        None,
                    );
                    cur_y += max_card_h + 26.0 * s;
                }

                // Takeaway callout
                if !props.takeaway.trim().is_empty() && takeaway_enter > 0.01 {
                    let tk_op = c_op * takeaway_enter;
                    let tk_sz = (if layout.is_vertical { 28.0 } else { 24.0 }) * s;
                    let tk_st = TextStyle {
                        role: FontRole::Sans,
                        size_px: tk_sz,
                        line_height_px: tk_sz * 1.32,
                        weight: 700,
                        color: palette.ink.with_opacity(tk_op),
                        align: None,
                    };
                    let tk_box = RenderSurface::measure_text(text_engine, &props.takeaway, max_w - 48.0 * s, tk_st);
                    let box_h = tk_box.height + 34.0 * s;
                    let dy = (1.0 - takeaway_enter) * 14.0 * s;
                    let bg_tk = if palette.is_dark { palette.navy } else { palette.bg_subtle };
                    surface.fill_rect(x, cur_y + dy, max_w, box_h, bg_tk.with_opacity(tk_op));
                    let strip_tk = if palette.is_dark { palette.ochre } else { palette.navy };
                    surface.fill_rect(x, cur_y + dy, (4.0 * s).max(2.0), box_h, strip_tk.with_opacity(tk_op));
                    surface.draw_text(
                        text_engine,
                        &props.takeaway,
                        x + 24.0 * s,
                        cur_y + dy + 17.0 * s,
                        max_w - 48.0 * s,
                        tk_st,
                        None,
                    );
                    cur_y += box_h + 18.0 * s;
                }

                if !props.source_note.trim().is_empty() && takeaway_enter > 0.01 {
                    let src_sz = (if layout.is_vertical { 19.0 } else { 17.0 }) * s;
                    surface.draw_text(
                        text_engine,
                        &props.source_note,
                        x,
                        cur_y,
                        max_w,
                        TextStyle {
                            role: FontRole::Mono,
                            size_px: src_sz,
                            line_height_px: src_sz * 1.25,
                            weight: 500,
                            color: palette.muted.with_opacity(c_op * takeaway_enter),
                            align: None,
                        },
                        None,
                    );
                }
            }

            Self::QuoteCard {
                props,
                palette,
                hero_accent,
                font_scale,
            } => {
                let masthead = localized_default_masthead(
                    "TRÍCH DẪN ĐỘC LẬP",
                    "独立レポート引用",
                    "독립 분석 인용",
                    &props.quote,
                );
                let (c_op, c_ty) = surface.draw_editorial_canvas_base(
                    text_engine,
                    palette,
                    &layout,
                    masthead,
                    "",
                    *hero_accent,
                    frame,
                    fps,
                    duration_in_frames,
                );
                let s = layout.scale * (*font_scale);
                let enter =
                    interpolate_clamped(frame, 0.0, (0.45 * fps).round(), 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                let op = c_op * enter;
                let dy = (1.0 - enter) * 24.0 * s;

                let pad_left = (if layout.is_vertical { 36.0 } else { 48.0 }) * s;
                let border_w = (5.0 * layout.scale).max(3.0);
                let max_text_w = layout.content_width - pad_left - border_w;
                let q_sz = (if layout.is_vertical { 50.0 } else { 52.0 }) * s;
                let line_h = q_sz * 1.34;

                let current_sec = frame / fps.max(1.0);
                let raw_tokens: Vec<(String, bool, bool)> = if !props.words.is_empty() {
                    props
                        .words
                        .iter()
                        .map(|w| {
                            (
                                w.word.clone(),
                                current_sec >= w.start && current_sec <= w.end,
                                current_sec > w.end,
                            )
                        })
                        .collect()
                } else {
                    let split: Vec<&str> = props.quote.split_whitespace().collect();
                    let end_f = ((duration_in_frames as f64) - (0.40 * fps).round()).max((0.50 * fps).round());
                    let prog_idx = interpolate_clamped(
                        frame,
                        (0.20 * fps).round(),
                        end_f,
                        0.0,
                        split.len() as f64,
                        Some(EDITORIAL_ENTER),
                    );
                    split
                        .iter()
                        .enumerate()
                        .map(|(idx, &tok)| {
                            let f_idx = idx as f64;
                            (tok.to_string(), f_idx <= prog_idx && f_idx + 1.0 > prog_idx, f_idx + 1.0 <= prog_idx)
                        })
                        .collect()
                };

                // Word-wrap tokens manually so each word gets exact active/past/future color highlight
                let space_w = q_sz * 0.28;
                let mut positioned: Vec<(String, f32, usize, Rgba)> = Vec::new();
                let mut cur_line = 0_usize;
                let mut cur_x = 0.0_f32;
                for (tok, active, past) in &raw_tokens {
                    let col = if *active {
                        hero_accent.with_opacity(op)
                    } else if *past {
                        palette.ink.with_opacity(op)
                    } else {
                        palette.muted.with_opacity(op)
                    };
                    let wb = RenderSurface::measure_text(
                        text_engine,
                        tok,
                        max_text_w,
                        TextStyle {
                            role: FontRole::Sans,
                            size_px: q_sz,
                            line_height_px: line_h,
                            weight: 800,
                            color: col,
                            align: None,
                        },
                    );
                    if cur_x > 0.0 && cur_x + wb.width > max_text_w {
                        cur_line += 1;
                        cur_x = 0.0;
                    }
                    positioned.push((tok.clone(), cur_x, cur_line, col));
                    cur_x += wb.width + space_w;
                }
                let quote_h = ((cur_line + 1) as f32) * line_h;
                let meta_h = if !props.author.trim().is_empty() || !props.role.trim().is_empty() {
                    95.0 * s
                } else {
                    0.0
                };
                let total_h = 68.0 * s + quote_h + meta_h;
                let start_y = layout.padding_top
                    + ((layout.content_height - total_h) * 0.5).max(0.0)
                    + c_ty
                    + dy;
                let base_x = layout.padding_x;
                let text_x = base_x + border_w + pad_left;

                if palette.is_transparent {
                    surface.fill_rounded_rect(
                        base_x - 20.0 * s,
                        start_y - 20.0 * s,
                        layout.content_width + 40.0 * s,
                        total_h + 40.0 * s,
                        4.0 * s,
                        palette.bg_subtle.with_opacity(op),
                    );
                }

                surface.fill_rect(base_x, start_y, border_w, total_h, hero_accent.with_opacity(op));

                // Opening quotation mark
                let mark_sz = (if layout.is_vertical { 88.0 } else { 96.0 }) * s;
                surface.draw_text(
                    text_engine,
                    "“",
                    text_x,
                    start_y - 10.0 * s,
                    120.0 * s,
                    TextStyle {
                        role: FontRole::Sans,
                        size_px: mark_sz,
                        line_height_px: mark_sz,
                        weight: 900,
                        color: hero_accent.with_opacity(op),
                        align: None,
                    },
                    None,
                );

                let words_top = start_y + 58.0 * s;
                for (tok, wx, wline, col) in positioned {
                    surface.draw_text(
                        text_engine,
                        &tok,
                        text_x + wx,
                        words_top + (wline as f32) * line_h,
                        max_text_w,
                        TextStyle {
                            role: FontRole::Sans,
                            size_px: q_sz,
                            line_height_px: line_h,
                            weight: 800,
                            color: col,
                            align: None,
                        },
                        None,
                    );
                }

                if meta_h > 0.0 {
                    let mut my = words_top + quote_h + 30.0 * s;
                    surface.fill_rect(text_x, my, max_text_w, 1.0, palette.hairline.with_opacity(op));
                    my += 18.0 * s;
                    if !props.author.trim().is_empty() {
                        let a_sz = (if layout.is_vertical { 30.0 } else { 26.0 }) * s;
                        let ab = surface.draw_text(
                            text_engine,
                            &props.author,
                            text_x,
                            my,
                            max_text_w,
                            TextStyle {
                                role: FontRole::Sans,
                                size_px: a_sz,
                                line_height_px: a_sz * 1.25,
                                weight: 800,
                                color: palette.ink.with_opacity(op),
                                align: None,
                            },
                            None,
                        );
                        my += ab.height + 6.0 * s;
                    }
                    if !props.role.trim().is_empty() {
                        let r_sz = (if layout.is_vertical { 22.0 } else { 19.0 }) * s;
                        surface.draw_text(
                            text_engine,
                            &props.role,
                            text_x,
                            my,
                            max_text_w,
                            TextStyle {
                                role: FontRole::Mono,
                                size_px: r_sz,
                                line_height_px: r_sz * 1.25,
                                weight: 500,
                                color: palette.muted.with_opacity(op),
                                align: None,
                            },
                            None,
                        );
                    }
                }
            }

            Self::TimelineMilestone {
                props,
                palette,
                hero_accent,
                font_scale,
            } => {
                let masthead = localized_default_masthead(
                    "DÒNG THỜI GIAN THỂ CHẾ",
                    "時系列アーカイブ",
                    "타임라인 기록",
                    &props.heading,
                );
                let (c_op, c_ty) = surface.draw_editorial_canvas_base(
                    text_engine,
                    palette,
                    &layout,
                    masthead,
                    "",
                    *hero_accent,
                    frame,
                    fps,
                    duration_in_frames,
                );
                let s = layout.scale * (*font_scale);
                let x = layout.padding_x;
                let max_w = layout.content_width;

                let head_enter =
                    interpolate_clamped(frame, 0.0, (0.40 * fps).round(), 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                let line_prog = interpolate_clamped(
                    frame,
                    (0.14 * fps).round(),
                    (0.80 * fps).round(),
                    0.0,
                    1.0,
                    Some(EDITORIAL_ENTER),
                ) as f32;

                let max_items = if layout.is_vertical { 4 } else { 5 };
                let items = &props.milestones[..props.milestones.len().min(max_items)];

                let mut cur_y = layout.padding_top + 16.0 * s + c_ty;
                surface.fill_rect(x, cur_y, max_w, (3.0 * s).max(2.0), palette.ink.with_opacity(c_op));
                cur_y += 20.0 * s;

                let h_sz = (if layout.is_vertical { 52.0 } else { 54.0 }) * s;
                let h_st = TextStyle {
                    role: FontRole::Sans,
                    size_px: h_sz,
                    line_height_px: h_sz * 1.16,
                    weight: 900,
                    color: palette.ink.with_opacity(c_op),
                    align: None,
                };
                let hb = RenderSurface::measure_text(text_engine, &props.heading, max_w, h_st);
                if head_enter > 0.02 && hb.height > 0.0 {
                    let clip = ClipBox {
                        x: (x - 4.0) as i32,
                        y: (cur_y - 12.0 * s) as i32,
                        w: (max_w + 16.0) as i32,
                        h: (hb.height + 24.0 * s) as i32,
                    };
                    let dy = (1.0 - head_enter) * (hb.height + 10.0 * s);
                    surface.draw_text(text_engine, &props.heading, x, cur_y + dy, max_w, h_st, Some(clip));
                }
                cur_y += hb.height + 34.0 * s;

                if layout.is_vertical {
                    let spine_x = x + 10.0 * s;
                    let card_x = x + 40.0 * s;
                    let card_w = max_w - 40.0 * s;
                    let spine_top = cur_y + 18.0 * s;
                    let mut list_y = cur_y;

                    for (idx, m) in items.iter().enumerate() {
                        let st_f = ((0.18 + (idx as f64) * 0.14) * fps).round();
                        let en_f = st_f + (0.38 * fps).round();
                        let ie =
                            interpolate_clamped(frame, st_f, en_f, 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                        let op = c_op * ie;
                        let dx = (1.0 - ie) * 24.0 * s;

                        let pad_x = (if m.highlight { 26.0 } else { 24.0 }) * s;
                        let pad_y = (if m.highlight { 22.0 } else { 16.0 }) * s;
                        let iw = (card_w - 2.0 * pad_x).max(40.0);

                        let y_st = TextStyle {
                            role: FontRole::Mono,
                            size_px: 22.0 * s,
                            line_height_px: 28.0 * s,
                            weight: 700,
                            color: (if m.highlight { *hero_accent } else { palette.cobalt }).with_opacity(op),
                            align: None,
                        };
                        let t_st = TextStyle {
                            role: FontRole::Sans,
                            size_px: 34.0 * s,
                            line_height_px: 34.0 * s * 1.24,
                            weight: 800,
                            color: palette.ink.with_opacity(op),
                            align: None,
                        };
                        let d_st = TextStyle {
                            role: FontRole::Sans,
                            size_px: 26.0 * s,
                            line_height_px: 26.0 * s * 1.34,
                            weight: 500,
                            color: palette.muted.with_opacity(op),
                            align: None,
                        };

                        let yb = RenderSurface::measure_text(text_engine, &m.year, iw, y_st);
                        let tb = RenderSurface::measure_text(text_engine, &m.title, iw, t_st);
                        let db = RenderSurface::measure_text(text_engine, &m.detail, iw, d_st);
                        let box_h = pad_y * 2.0
                            + yb.height
                            + 8.0 * s
                            + tb.height
                            + if db.height > 0.0 { 8.0 * s + db.height } else { 0.0 };

                        if ie > 0.01 {
                            if m.highlight || palette.is_transparent {
                                surface.fill_rect(card_x + dx, list_y, card_w, box_h, palette.bg_subtle.with_opacity(op));
                            }
                            let left_b = if m.highlight {
                                ((4.0 * s).max(2.0), hero_accent.with_opacity(op))
                            } else {
                                (1.0, palette.hairline.with_opacity(op))
                            };
                            surface.stroke_rect_borders(
                                card_x + dx,
                                list_y,
                                card_w,
                                box_h,
                                None,
                                None,
                                Some((1.0, palette.hairline.with_opacity(op))),
                                Some(left_b),
                            );
                            // Crisp square node marker on spine
                            let node_sz = (10.0 * s).max(4.0);
                            surface.fill_rect(
                                spine_x - node_sz * 0.5 + 1.0,
                                list_y + 26.0 * s,
                                node_sz,
                                node_sz,
                                (if m.highlight { *hero_accent } else { palette.muted }).with_opacity(op),
                            );

                            let mut ty = list_y + pad_y;
                            surface.draw_text(text_engine, &m.year, card_x + dx + pad_x, ty, iw, y_st, None);
                            ty += yb.height + 8.0 * s;
                            surface.draw_text(text_engine, &m.title, card_x + dx + pad_x, ty, iw, t_st, None);
                            ty += tb.height + 8.0 * s;
                            if db.height > 0.0 {
                                surface.draw_text(text_engine, &m.detail, card_x + dx + pad_x, ty, iw, d_st, None);
                            }
                        }
                        list_y += box_h + 22.0 * s;
                    }
                    let spine_full = (list_y - spine_top - 24.0 * s).max(0.0);
                    surface.fill_rect(
                        spine_x,
                        spine_top,
                        (2.0 * s).max(1.0),
                        spine_full * line_prog,
                        palette.hairline.with_opacity(c_op),
                    );
                } else if !items.is_empty() {
                    // Horizontal multi-column timeline for 16:9
                    surface.fill_rect(
                        x,
                        cur_y,
                        max_w * line_prog,
                        (2.0 * s).max(1.0),
                        palette.hairline.with_opacity(c_op),
                    );
                    cur_y += 26.0 * s;
                    let gap_x = 24.0 * s;
                    let n = items.len() as f32;
                    let col_w = ((max_w - gap_x * (n - 1.0)) / n).max(80.0);

                    for (idx, m) in items.iter().enumerate() {
                        let st_f = ((0.18 + (idx as f64) * 0.12) * fps).round();
                        let en_f = st_f + (0.38 * fps).round();
                        let ie =
                            interpolate_clamped(frame, st_f, en_f, 0.0, 1.0, Some(EDITORIAL_ENTER)) as f32;
                        if ie <= 0.01 {
                            continue;
                        }
                        let op = c_op * ie;
                        let dy = (1.0 - ie) * 20.0 * s;
                        let cx = x + (idx as f32) * (col_w + gap_x);
                        let cy = cur_y + dy;
                        let iw = (col_w - 40.0 * s).max(40.0);

                        let y_st = TextStyle {
                            role: FontRole::Mono,
                            size_px: 22.0 * s,
                            line_height_px: 28.0 * s,
                            weight: 700,
                            color: (if m.highlight { *hero_accent } else { palette.cobalt }).with_opacity(op),
                            align: None,
                        };
                        let t_st = TextStyle {
                            role: FontRole::Sans,
                            size_px: 28.0 * s,
                            line_height_px: 28.0 * s * 1.24,
                            weight: 800,
                            color: palette.ink.with_opacity(op),
                            align: None,
                        };
                        let d_st = TextStyle {
                            role: FontRole::Sans,
                            size_px: 21.0 * s,
                            line_height_px: 21.0 * s * 1.35,
                            weight: 500,
                            color: palette.muted.with_opacity(op),
                            align: None,
                        };

                        let yb = RenderSurface::measure_text(text_engine, &m.year, iw, y_st);
                        let tb = RenderSurface::measure_text(text_engine, &m.title, iw, t_st);
                        let db = RenderSurface::measure_text(text_engine, &m.detail, iw, d_st);
                        let box_h = 44.0 * s
                            + yb.height
                            + 10.0 * s
                            + tb.height
                            + if db.height > 0.0 { 10.0 * s + db.height } else { 0.0 };

                        if m.highlight || palette.is_transparent {
                            surface.fill_rect(cx, cy, col_w, box_h, palette.bg_subtle.with_opacity(op));
                        }
                        let top_b = if m.highlight {
                            ((4.0 * s).max(2.0), hero_accent.with_opacity(op))
                        } else {
                            (1.0, palette.hairline.with_opacity(op))
                        };
                        surface.stroke_rect_borders(cx, cy, col_w, box_h, Some(top_b), None, None, None);

                        let mut ty = cy + 22.0 * s;
                        surface.draw_text(text_engine, &m.year, cx + 20.0 * s, ty, iw, y_st, None);
                        ty += yb.height + 10.0 * s;
                        surface.draw_text(text_engine, &m.title, cx + 20.0 * s, ty, iw, t_st, None);
                        ty += tb.height + 10.0 * s;
                        if db.height > 0.0 {
                            surface.draw_text(text_engine, &m.detail, cx + 20.0 * s, ty, iw, d_st, None);
                        }
                    }
                }
            }
        }

        surface.finalize_to_straight_rgba(self.palette(), frame_seed)
    }
}
