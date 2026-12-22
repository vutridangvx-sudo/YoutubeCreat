//! Zero-Browser Strict Chart Grammar Engine (`charts.rs`).
//!
//! Renders the 4 broadcast-approved animated chart types directly in pure Rust
//! (`tiny-skia` + `cosmic-text` + `rayon` + 180° Linear-Light Motion Blur):
//!   1. `bar_chart`       — Zero-baseline vertical or horizontal staggered bars + ticking labels
//!   2. `line_chart`      — Multi-series progressive curve/polyline + translucent area + milestones
//!   3. `donut_breakdown` — Sweeping ring sectors + center hero KPI + clean legend/callouts
//!   4. `sankey_flow`     — Topological multi-stage flow nodes + smooth cubic Bezier ribbons
//!
//! Supports `dark_editorial` (`tactile_doc_dark`), `parchment` (`editorial_print`), and
//! `transparent_overlay` (true 8-bit straight RGBA alpha floating over live B-roll!).

use crate::canvas::{
    FontRole, RenderSurface, TextEngine, TextStyle, shared_font_db, text_needs_cjk_fonts,
};
use crate::math::{Rgba, blend_subframes_linear_light};
use cosmic_text::Align;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;
use std::f32::consts::PI;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::Arc;
use std::time::Instant;
use tiny_skia::{
    Color as SkColor, FillRule, GradientStop, LineCap, LineJoin, LinearGradient, Paint,
    PathBuilder, Point, SpreadMode, Stroke, StrokeDash, Transform,
};

pub const SUPPORTED_CHART_MODES: &[&str] = &[
    "bar_chart",
    "line_chart",
    "donut_breakdown",
    "sankey_flow",
];

#[derive(Clone, Debug, Default, Deserialize)]
pub struct ChartBarItem {
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub value: f64,
    #[serde(default)]
    pub color: String,
    #[serde(default)]
    pub highlight: bool,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct ChartLineSeries {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub values: Vec<f64>,
    #[serde(default)]
    pub color: String,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct ChartMilestone {
    #[serde(default)]
    pub x: Value,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub color: String,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct SankeyNodeSpec {
    pub name: String,
    #[serde(default)]
    pub color: String,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct SankeyLinkSpec {
    pub source: String,
    pub target: String,
    #[serde(default = "default_one")]
    pub value: f64,
}

fn default_one() -> f64 {
    1.0
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct WebChartSpec {
    #[serde(default)]
    pub mode: String,
    #[serde(rename = "type", default)]
    pub chart_type: String,
    #[serde(default)]
    pub theme: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub subtitle: String,
    #[serde(default)]
    pub kicker: String,
    #[serde(default)]
    pub source: String,
    #[serde(default)]
    pub source_note: String,
    #[serde(default)]
    pub hero_stat: String,
    #[serde(default)]
    pub hero_label: String,
    #[serde(default)]
    pub target_market: String,
    #[serde(default)]
    pub lang: String,
    #[serde(default)]
    pub decimals: Option<usize>,
    #[serde(default)]
    pub prefix: String,
    #[serde(default)]
    pub suffix: String,
    #[serde(default)]
    pub unit: String,
    #[serde(default)]
    pub anim_duration_sec: Option<f64>,
    // Bar / Donut shared items
    #[serde(default)]
    pub items: Vec<ChartBarItem>,
    #[serde(default)]
    pub data: Vec<ChartBarItem>,
    #[serde(default)]
    pub labels: Vec<String>,
    #[serde(default)]
    pub values: Vec<f64>,
    #[serde(default)]
    pub orientation: String,
    #[serde(default)]
    pub highlight_index: Option<isize>,
    #[serde(default)]
    pub highlight_label: String,
    // Line chart
    #[serde(default)]
    pub x_labels: Vec<String>,
    #[serde(default)]
    pub series: Vec<ChartLineSeries>,
    #[serde(default)]
    pub y_min: Option<f64>,
    #[serde(default)]
    pub y_max: Option<f64>,
    #[serde(default)]
    pub milestones: Vec<ChartMilestone>,
    // Donut center KPI
    #[serde(default)]
    pub center_value: String,
    #[serde(default)]
    pub center_label: String,
    // Sankey
    #[serde(default)]
    pub nodes: Vec<SankeyNodeSpec>,
    #[serde(default)]
    pub links: Vec<SankeyLinkSpec>,
}

#[derive(Clone, Copy, Debug)]
struct ChartPalette {
    is_transparent: bool,
    is_dark: bool,
    stage_bg: Rgba,
    card_bg: Rgba,
    card_border: Rgba,
    top_strip: Rgba,
    text_main: Rgba,
    text_muted: Rgba,
    grid_line: Rgba,
    accent_hi: Rgba,
    bar_neutral: Rgba,
    series_colors: [Rgba; 6],
}

impl ChartPalette {
    fn from_theme(theme_raw: &str) -> Self {
        let key = theme_raw.trim().to_ascii_lowercase();
        if key == "parchment" || key == "editorial_print" || key == "light" {
            Self {
                is_transparent: false,
                is_dark: false,
                stage_bg: Rgba::rgb(0xEF, 0xE7, 0xD6),
                card_bg: Rgba::new(0xFA, 0xF7, 0xF0, 244),
                card_border: Rgba::new(40, 34, 26, 46),
                top_strip: Rgba::rgb(0x16, 0x26, 0x3A),
                text_main: Rgba::rgb(0x18, 0x1A, 0x1C),
                text_muted: Rgba::rgb(0x56, 0x50, 0x46),
                grid_line: Rgba::new(40, 34, 26, 36),
                accent_hi: Rgba::rgb(0xC8, 0x4B, 0x31),
                bar_neutral: Rgba::rgb(0x3B, 0x4D, 0x63),
                series_colors: [
                    Rgba::rgb(0x1D, 0x4E, 0x89),
                    Rgba::rgb(0xC8, 0x4B, 0x31),
                    Rgba::rgb(0x1B, 0x66, 0x5B),
                    Rgba::rgb(0xB8, 0x74, 0x14),
                    Rgba::rgb(0x47, 0x55, 0x69),
                    Rgba::rgb(0x6D, 0x4C, 0x3D),
                ],
            }
        } else if key == "transparent_overlay" || key == "transparent" || key == "rgba_overlay" {
            Self {
                is_transparent: true,
                is_dark: true,
                stage_bg: Rgba::new(0, 0, 0, 0),
                card_bg: Rgba::new(20, 20, 19, 238),
                card_border: Rgba::rgb(0x4A, 0x46, 0x3E),
                top_strip: Rgba::rgb(0xD8, 0xA2, 0x3A),
                text_main: Rgba::rgb(0xED, 0xE9, 0xDF),
                text_muted: Rgba::rgb(0xA4, 0x9F, 0x95),
                grid_line: Rgba::new(237, 233, 223, 34),
                accent_hi: Rgba::rgb(0xD8, 0xA2, 0x3A),
                bar_neutral: Rgba::rgb(0x5B, 0x6B, 0x7C),
                series_colors: [
                    Rgba::rgb(0xD8, 0xA2, 0x3A),
                    Rgba::rgb(0x5B, 0x8D, 0xBE),
                    Rgba::rgb(0x3F, 0x91, 0x85),
                    Rgba::rgb(0xC8, 0x4B, 0x31),
                    Rgba::rgb(0x9A, 0x96, 0x8C),
                    Rgba::rgb(0x7C, 0x98, 0x85),
                ],
            }
        } else {
            // `dark_editorial` / `tactile_doc_dark`
            Self {
                is_transparent: false,
                is_dark: true,
                stage_bg: Rgba::rgb(0x10, 0x12, 0x16),
                card_bg: Rgba::rgb(0x18, 0x1B, 0x20),
                card_border: Rgba::rgb(0x30, 0x36, 0x3D),
                top_strip: Rgba::rgb(0xD8, 0xA2, 0x3A),
                text_main: Rgba::rgb(0xF2, 0xF0, 0xEA),
                text_muted: Rgba::rgb(0xA6, 0xAD, 0xB6),
                grid_line: Rgba::new(240, 246, 252, 34),
                accent_hi: Rgba::rgb(0xE5, 0xAE, 0x44),
                bar_neutral: Rgba::rgb(0x4A, 0x5B, 0x70),
                series_colors: [
                    Rgba::rgb(0xE5, 0xAE, 0x44),
                    Rgba::rgb(0x5B, 0x8D, 0xBE),
                    Rgba::rgb(0x3F, 0x91, 0x85),
                    Rgba::rgb(0xC8, 0x4B, 0x31),
                    Rgba::rgb(0x8B, 0x94, 0x9E),
                    Rgba::rgb(0x7A, 0x9E, 0x7E),
                ],
            }
        }
    }
}

#[inline]
fn ease_out_cubic(x: f64) -> f64 {
    let t = x.clamp(0.0, 1.0);
    1.0 - (1.0 - t).powi(3)
}

#[inline]
fn ease_out_quart(x: f64) -> f64 {
    let t = x.clamp(0.0, 1.0);
    1.0 - (1.0 - t).powi(4)
}

fn nice_axis_max(v: f64) -> f64 {
    let val = v.abs().max(1.0);
    let exp = val.log10().floor();
    let base = 10.0_f64.powf(exp);
    let norm = val / base;
    let nice = if norm <= 1.2 {
        1.2
    } else if norm <= 1.5 {
        1.5
    } else if norm <= 2.0 {
        2.0
    } else if norm <= 2.5 {
        2.5
    } else if norm <= 3.0 {
        3.0
    } else if norm <= 4.0 {
        4.0
    } else if norm <= 5.0 {
        5.0
    } else if norm <= 6.0 {
        6.0
    } else if norm <= 8.0 {
        8.0
    } else {
        10.0
    };
    nice * base
}

pub fn format_market_number(
    val: f64,
    decimals: usize,
    prefix: &str,
    suffix: &str,
    market: &str,
) -> String {
    let m = market.trim().to_ascii_lowercase();
    let comma_thousands = matches!(m.as_str(), "ja" | "en" | "ko" | "zh");
    let neg = val < 0.0;
    let abs_v = val.abs();
    let raw = format!("{:.prec$}", abs_v, prec = decimals);
    let mut sp = raw.split('.');
    let int_p = sp.next().unwrap_or("0");
    let dec_p = sp.next();

    let sep = if comma_thousands { ',' } else { '.' };
    let dec_sep = if comma_thousands { '.' } else { ',' };

    let bytes = int_p.as_bytes();
    let mut grouped = String::with_capacity(bytes.len() + bytes.len() / 3);
    for (i, &b) in bytes.iter().enumerate() {
        if i > 0 && (bytes.len() - i) % 3 == 0 {
            grouped.push(sep);
        }
        grouped.push(b as char);
    }
    let sign = if neg && grouped != "0" { "-" } else { "" };
    if let Some(dp) = dec_p {
        if decimals > 0 {
            return format!("{prefix}{sign}{grouped}{dec_sep}{dp}{suffix}");
        }
    }
    format!("{prefix}{sign}{grouped}{suffix}")
}

pub struct PreparedChart {
    pub spec: WebChartSpec,
    pub mode: String,
    pub market: String,
    palette: ChartPalette,
}

impl PreparedChart {
    pub fn build(raw: &Value) -> Result<Self, String> {
        let spec: WebChartSpec =
            serde_json::from_value(raw.clone()).map_err(|e| format!("Invalid WebChartSpec: {e}"))?;
        let mode_raw = if !spec.mode.trim().is_empty() {
            spec.mode.trim()
        } else if !spec.chart_type.trim().is_empty() {
            spec.chart_type.trim()
        } else {
            "bar_chart"
        };
        let mode = mode_raw.to_ascii_lowercase();
        let mkt_raw = if !spec.target_market.trim().is_empty() {
            spec.target_market.trim()
        } else if !spec.lang.trim().is_empty() {
            spec.lang.trim()
        } else {
            "vi"
        };
        let market = mkt_raw
            .to_ascii_lowercase()
            .split(['-', '_'])
            .next()
            .unwrap_or("vi")
            .to_string();
        let theme = if spec.theme.trim().is_empty() {
            "dark_editorial"
        } else {
            spec.theme.trim()
        };
        let palette = ChartPalette::from_theme(theme);
        Ok(Self {
            spec,
            mode,
            market,
            palette,
        })
    }

    pub fn render_frame_rgba(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        prog: f64,
        t_sec: f64,
        total_dur: f64,
        frame_seed: u32,
    ) -> Vec<u8> {
        let w = surface.width();
        let h = surface.height();
        let wf = w as f32;
        let hf = h as f32;
        let is_wide = w >= h;
        let scale = if is_wide {
            (wf / 1920.0).min(hf / 1080.0)
        } else {
            (wf / 1080.0).min(hf / 1920.0)
        }
        .max(0.35);

        surface.clear(self.palette.stage_bg);

        let p_in = ease_out_cubic(t_sec / 0.30) as f32;
        let rem = (total_dur - t_sec).max(0.0);
        let fade_out = if rem < 0.24 {
            (rem / 0.24).clamp(0.0, 1.0) as f32
        } else {
            1.0
        };
        let op = (p_in * fade_out).clamp(0.0, 1.0);
        let slide_y = (1.0 - p_in) * 18.0 * scale;

        let (pad_top, pad_right, pad_bot, pad_left) = if !self.palette.is_transparent {
            if is_wide {
                (46.0 * scale, 72.0 * scale, 46.0 * scale, 72.0 * scale)
            } else {
                (185.0 * scale, 38.0 * scale, 465.0 * scale, 38.0 * scale)
            }
        } else if is_wide {
            (72.0 * scale, 110.0 * scale, 96.0 * scale, 110.0 * scale)
        } else {
            (235.0 * scale, 44.0 * scale, 475.0 * scale, 44.0 * scale)
        };

        let card_x = pad_left;
        let card_y = pad_top + slide_y;
        let card_w = (wf - pad_left - pad_right).max(120.0);
        let card_h = (hf - pad_top - pad_bot).max(120.0);

        // Card container + crisp 1px border + top accent bar
        if self.palette.is_transparent {
            // Soft outer drop-shadow under floating RGBA card
            surface.fill_rounded_rect(
                card_x + 6.0 * scale,
                card_y + 10.0 * scale,
                card_w,
                card_h,
                3.0 * scale,
                Rgba::new(0, 0, 0, (125.0 * op) as u8),
            );
        }
        surface.fill_rounded_rect(
            card_x,
            card_y,
            card_w,
            card_h,
            2.5 * scale,
            self.palette.card_bg.with_opacity(op),
        );
        let b_col = self.palette.card_border.with_opacity(op);
        surface.stroke_rect_borders(
            card_x,
            card_y,
            card_w,
            card_h,
            Some(((5.0 * scale).max(2.0), self.palette.top_strip.with_opacity(op))),
            Some((1.0, b_col)),
            Some((1.0, b_col)),
            Some((1.0, b_col)),
        );

        let in_pad_x = (if is_wide { 52.0 } else { 34.0 }) * scale;
        let in_pad_top = (if is_wide { 36.0 } else { 32.0 }) * scale;
        let in_pad_bot = (if is_wide { 26.0 } else { 24.0 }) * scale;
        let inner_x = card_x + in_pad_x;
        let inner_w = (card_w - 2.0 * in_pad_x).max(80.0);
        let mut cur_y = card_y + in_pad_top;

        // Optional Hero KPI Box on top-right
        let mut header_left_w = inner_w;
        if !self.spec.hero_stat.trim().is_empty() {
            let h_val_sz = (if is_wide { 38.0 } else { 30.0 }) * scale;
            let h_lbl_sz = (if is_wide { 14.0 } else { 13.0 }) * scale;
            let hv_st = TextStyle {
                role: FontRole::Sans,
                size_px: h_val_sz,
                line_height_px: h_val_sz * 1.08,
                weight: 900,
                color: self.palette.accent_hi.with_opacity(op),
                align: Some(Align::Right),
            };
            let hl_st = TextStyle {
                role: FontRole::Mono,
                size_px: h_lbl_sz,
                line_height_px: h_lbl_sz * 1.2,
                weight: 700,
                color: self.palette.text_muted.with_opacity(op),
                align: Some(Align::Right),
            };
            let vb = RenderSurface::measure_text(te, &self.spec.hero_stat, inner_w * 0.4, hv_st);
            let lb = RenderSurface::measure_text(
                te,
                &self.spec.hero_label.to_uppercase(),
                inner_w * 0.4,
                hl_st,
            );
            let box_w = (vb.width.max(lb.width) + 38.0 * scale).max(110.0 * scale);
            let box_h = vb.height + (if lb.height > 0.0 { 6.0 * scale + lb.height } else { 0.0 }) + 22.0 * scale;
            let bx = inner_x + inner_w - box_w;
            surface.fill_rounded_rect(
                bx,
                cur_y,
                box_w,
                box_h,
                2.5 * scale,
                self.palette.accent_hi.with_opacity(0.13 * op),
            );
            let hb = self.palette.accent_hi.with_opacity(0.45 * op);
            surface.stroke_rect_borders(
                bx,
                cur_y,
                box_w,
                box_h,
                Some((1.0, hb)),
                Some((1.0, hb)),
                Some((1.0, hb)),
                Some((1.0, hb)),
            );
            surface.draw_text(
                te,
                &self.spec.hero_stat,
                bx + 14.0 * scale,
                cur_y + 10.0 * scale,
                box_w - 28.0 * scale,
                hv_st,
                None,
            );
            if lb.height > 0.0 {
                surface.draw_text(
                    te,
                    &self.spec.hero_label.to_uppercase(),
                    bx + 14.0 * scale,
                    cur_y + 14.0 * scale + vb.height,
                    box_w - 28.0 * scale,
                    hl_st,
                    None,
                );
            }
            header_left_w = (inner_w - box_w - 24.0 * scale).max(100.0);
        }

        // Header: Kicker + Title + Subtitle
        if !self.spec.kicker.trim().is_empty() {
            let k_sz = (if is_wide { 17.0 } else { 18.0 }) * scale;
            let kb = surface.draw_text(
                te,
                &self.spec.kicker.to_uppercase(),
                inner_x,
                cur_y,
                header_left_w,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: k_sz,
                    line_height_px: k_sz * 1.25,
                    weight: 700,
                    color: self.palette.accent_hi.with_opacity(op),
                    align: None,
                },
                None,
            );
            cur_y += kb.height + 6.0 * scale;
        }
        if !self.spec.title.trim().is_empty() {
            let t_sz = (if is_wide { 36.0 } else { 34.0 }) * scale;
            let tb = surface.draw_text(
                te,
                &self.spec.title,
                inner_x,
                cur_y,
                header_left_w,
                TextStyle {
                    role: FontRole::Sans,
                    size_px: t_sz,
                    line_height_px: t_sz * 1.18,
                    weight: 900,
                    color: self.palette.text_main.with_opacity(op),
                    align: None,
                },
                None,
            );
            cur_y += tb.height + 6.0 * scale;
        }
        if !self.spec.subtitle.trim().is_empty() {
            let s_sz = (if is_wide { 21.0 } else { 20.0 }) * scale;
            let sb = surface.draw_text(
                te,
                &self.spec.subtitle,
                inner_x,
                cur_y,
                header_left_w,
                TextStyle {
                    role: FontRole::Sans,
                    size_px: s_sz,
                    line_height_px: s_sz * 1.3,
                    weight: 500,
                    color: self.palette.text_muted.with_opacity(op),
                    align: None,
                },
                None,
            );
            cur_y += sb.height + 10.0 * scale;
        }

        surface.fill_rect(inner_x, cur_y + 4.0 * scale, inner_w, 1.0, self.palette.grid_line.with_opacity(op));
        cur_y += 22.0 * scale;

        // Footer source note reservation
        let src_raw = if !self.spec.source.trim().is_empty() {
            self.spec.source.trim()
        } else {
            self.spec.source_note.trim()
        };
        let footer_h = if src_raw.is_empty() { 0.0 } else { 28.0 * scale };
        let plot_y = cur_y;
        let plot_h = (card_y + card_h - in_pad_bot - footer_h - plot_y).max(60.0);

        match self.mode.as_str() {
            "line_chart" => self.draw_line_chart(surface, te, inner_x, plot_y, inner_w, plot_h, prog, op, scale),
            "donut_breakdown" => {
                self.draw_donut_chart(surface, te, inner_x, plot_y, inner_w, plot_h, prog, op, scale, is_wide)
            }
            "sankey_flow" => self.draw_sankey_chart(surface, te, inner_x, plot_y, inner_w, plot_h, prog, op, scale),
            _ => self.draw_bar_chart(surface, te, inner_x, plot_y, inner_w, plot_h, prog, op, scale, is_wide),
        }

        if !src_raw.is_empty() {
            let prefix = match self.market.as_str() {
                "ja" => "出典: ",
                "pl" => "Źródło: ",
                "de" => "Quelle: ",
                "ko" => "출처: ",
                "vi" => "Nguồn: ",
                _ => "Source: ",
            };
            let src_sz = (if is_wide { 15.5 } else { 15.0 }) * scale;
            surface.draw_text(
                te,
                &format!("{prefix}{src_raw}"),
                inner_x,
                card_y + card_h - in_pad_bot - 18.0 * scale,
                inner_w,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: src_sz,
                    line_height_px: src_sz * 1.2,
                    weight: 500,
                    color: self.palette.text_muted.with_opacity(0.85 * op),
                    align: None,
                },
                None,
            );
        }

        // Apply subtle grain/vignette ONLY on opaque full-frame charts (preserve 0-alpha background on transparent_overlay!)
        let finish = if self.palette.is_transparent {
            crate::theme::BroadcastPalette::from_name(Some("transparent_overlay"))
        } else if self.palette.is_dark {
            crate::theme::BroadcastPalette::from_name(Some("tactile_doc_dark"))
        } else {
            crate::theme::BroadcastPalette::from_name(Some("editorial_print"))
        };
        surface.finalize_to_straight_rgba(&finish, frame_seed)
    }

    fn effective_suffix(&self) -> &str {
        if !self.spec.suffix.is_empty() {
            &self.spec.suffix
        } else {
            &self.spec.unit
        }
    }

    fn resolved_items(&self) -> Vec<(String, f64, Option<Rgba>, bool)> {
        let src = if !self.spec.items.is_empty() {
            &self.spec.items
        } else {
            &self.spec.data
        };
        let hi_idx = self.spec.highlight_index.unwrap_or(-1);
        let hi_lbl = self.spec.highlight_label.trim().to_ascii_lowercase();

        if !src.is_empty() {
            src.iter()
                .enumerate()
                .map(|(i, it)| {
                    let lbl = if !it.label.trim().is_empty() {
                        it.label.trim().to_string()
                    } else {
                        it.name.trim().to_string()
                    };
                    let is_hi = it.highlight
                        || (hi_idx >= 0 && (i as isize) == hi_idx)
                        || (!hi_lbl.is_empty() && lbl.to_ascii_lowercase().contains(&hi_lbl));
                    let col = Rgba::from_hex(&it.color)
                        .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)));
                    (lbl, it.value, col, is_hi)
                })
                .collect()
        } else if !self.spec.labels.is_empty() {
            let n = self.spec.labels.len();
            self.spec
                .labels
                .iter()
                .enumerate()
                .map(|(i, l)| {
                    let v = self.spec.values.get(i).copied().unwrap_or(0.0);
                    (l.clone(), v, None, i + 1 == n)
                })
                .collect()
        } else {
            Vec::new()
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_bar_chart(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        px: f32,
        py: f32,
        pw: f32,
        ph: f32,
        prog: f64,
        op: f32,
        scale: f32,
        is_wide: bool,
    ) {
        let items = self.resolved_items();
        if items.is_empty() {
            return;
        }
        let dec = self.spec.decimals.unwrap_or(1);
        let pre = &self.spec.prefix;
        let suf = self.effective_suffix();
        let max_v = nice_axis_max(items.iter().map(|it| it.1).fold(1.0_f64, f64::max));
        let horiz = self.spec.orientation.trim().eq_ignore_ascii_case("horizontal");
        let n = items.len();
        let font_sz = (if is_wide { 21.0 } else { 23.0 }) * scale;

        if horiz {
            let lbl_col_w = (pw * 0.28).clamp(120.0 * scale, 340.0 * scale);
            let val_pad_r = 135.0 * scale;
            let bar_area_x = px + lbl_col_w + 16.0 * scale;
            let bar_area_w = (pw - lbl_col_w - val_pad_r - 16.0 * scale).max(60.0);
            let row_h = ph / (n.max(1) as f32);
            let bar_h = (row_h * 0.54).clamp(14.0 * scale, 58.0 * scale);

            // Vertical grid lines
            for g in 0..=4 {
                let gx = bar_area_x + bar_area_w * ((g as f32) / 4.0);
                draw_dashed_line(
                    surface,
                    gx,
                    py,
                    gx,
                    py + ph,
                    1.0,
                    self.palette.grid_line.with_opacity(op),
                    scale,
                );
            }

            for (i, (lbl, val, custom_col, is_hi)) in items.iter().enumerate() {
                let stagger = (i as f64) * (0.28 / (n.max(1) as f64));
                let lp = ease_out_quart((prog - stagger) / (1.0 - stagger).max(0.25)) as f32;
                let cur_v = (*val) * (lp as f64);
                let w_bar = (((cur_v / max_v).clamp(0.0, 1.0)) as f32) * bar_area_w;
                let cy = py + (i as f32) * row_h + (row_h - bar_h) * 0.5;
                let col = custom_col.unwrap_or(if *is_hi {
                    self.palette.accent_hi
                } else {
                    self.palette.bar_neutral
                });

                surface.draw_text(
                    te,
                    lbl,
                    px,
                    cy + (bar_h - font_sz * 1.2) * 0.5,
                    lbl_col_w,
                    TextStyle {
                        role: FontRole::Sans,
                        size_px: font_sz,
                        line_height_px: font_sz * 1.2,
                        weight: if *is_hi { 800 } else { 700 },
                        color: self.palette.text_main.with_opacity(op),
                        align: Some(Align::Right),
                    },
                    None,
                );
                surface.fill_rounded_rect(bar_area_x, cy, w_bar.max(2.0), bar_h, 3.0 * scale, col.with_opacity(op));

                let val_txt = format_market_number(cur_v, dec, pre, suf, &self.market);
                surface.draw_text(
                    te,
                    &val_txt,
                    bar_area_x + w_bar + 12.0 * scale,
                    cy + (bar_h - font_sz * 1.2) * 0.5,
                    val_pad_r + 40.0 * scale,
                    TextStyle {
                        role: FontRole::Mono,
                        size_px: font_sz,
                        line_height_px: font_sz * 1.2,
                        weight: 800,
                        color: (if *is_hi { col } else { self.palette.text_main }).with_opacity(op),
                        align: None,
                    },
                    None,
                );
            }
        } else {
            // Vertical zero-baseline columns
            let axis_l = 88.0 * scale;
            let top_pad = 36.0 * scale;
            let bot_lbl_h = 54.0 * scale;
            let chart_x = px + axis_l;
            let chart_w = (pw - axis_l - 16.0 * scale).max(80.0);
            let chart_y = py + top_pad;
            let chart_h = (ph - top_pad - bot_lbl_h).max(60.0);
            let base_y = chart_y + chart_h;

            for g in 0..=4 {
                let frac = (g as f32) / 4.0;
                let gy = base_y - chart_h * frac;
                if g == 0 {
                    surface.fill_rect(chart_x, gy, chart_w, 1.8 * scale, self.palette.grid_line.with_opacity(op));
                } else {
                    draw_dashed_line(
                        surface,
                        chart_x,
                        gy,
                        chart_x + chart_w,
                        gy,
                        1.0,
                        self.palette.grid_line.with_opacity(op),
                        scale,
                    );
                }
                let tick_v = max_v * (frac as f64);
                let tick_s = format_market_number(tick_v, 0, pre, suf, &self.market);
                let tick_sz = (font_sz - 4.0 * scale).max(12.0);
                surface.draw_text(
                    te,
                    &tick_s,
                    px,
                    gy - tick_sz * 0.6,
                    axis_l - 14.0 * scale,
                    TextStyle {
                        role: FontRole::Mono,
                        size_px: tick_sz,
                        line_height_px: tick_sz * 1.2,
                        weight: 600,
                        color: self.palette.text_muted.with_opacity(op),
                        align: Some(Align::Right),
                    },
                    None,
                );
            }

            let slot_w = chart_w / (n.max(1) as f32);
            let bar_w = (slot_w * 0.54).clamp(18.0 * scale, 86.0 * scale);

            for (i, (lbl, val, custom_col, is_hi)) in items.iter().enumerate() {
                let stagger = (i as f64) * (0.28 / (n.max(1) as f64));
                let lp = ease_out_quart((prog - stagger) / (1.0 - stagger).max(0.25)) as f32;
                let cur_v = (*val) * (lp as f64);
                let h_bar = (((cur_v / max_v).clamp(0.0, 1.0)) as f32) * chart_h;
                let bx = chart_x + (i as f32) * slot_w + (slot_w - bar_w) * 0.5;
                let by = base_y - h_bar;
                let col = custom_col.unwrap_or(if *is_hi {
                    self.palette.accent_hi
                } else {
                    self.palette.bar_neutral
                });

                if h_bar > 1.0 {
                    surface.fill_rounded_rect(bx, by, bar_w, h_bar, 3.0 * scale, col.with_opacity(op));
                }

                // Value label above bar
                let val_txt = format_market_number(cur_v, dec, pre, suf, &self.market);
                surface.draw_text(
                    te,
                    &val_txt,
                    chart_x + (i as f32) * slot_w,
                    (by - font_sz * 1.35).max(py),
                    slot_w,
                    TextStyle {
                        role: FontRole::Mono,
                        size_px: font_sz,
                        line_height_px: font_sz * 1.2,
                        weight: 900,
                        color: (if *is_hi { col } else { self.palette.text_main }).with_opacity(op),
                        align: Some(Align::Center),
                    },
                    None,
                );

                // X category label
                surface.draw_text(
                    te,
                    lbl,
                    chart_x + (i as f32) * slot_w,
                    base_y + 12.0 * scale,
                    slot_w,
                    TextStyle {
                        role: FontRole::Sans,
                        size_px: (font_sz - 1.5 * scale).max(13.0),
                        line_height_px: font_sz * 1.2,
                        weight: 800,
                        color: self.palette.text_main.with_opacity(op),
                        align: Some(Align::Center),
                    },
                    None,
                );
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_line_chart(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        px: f32,
        py: f32,
        pw: f32,
        ph: f32,
        prog: f64,
        op: f32,
        scale: f32,
    ) {
        let x_labels = if !self.spec.x_labels.is_empty() {
            &self.spec.x_labels
        } else {
            &self.spec.labels
        };
        let n_pts = x_labels
            .len()
            .max(self.spec.series.first().map(|s| s.values.len()).unwrap_or(0));
        if n_pts < 2 || self.spec.series.is_empty() {
            return;
        }

        let dec = self.spec.decimals.unwrap_or(1);
        let pre = &self.spec.prefix;
        let suf = self.effective_suffix();

        let mut all_min = 0.0_f64;
        let mut all_max = 1.0_f64;
        for sr in &self.spec.series {
            for &v in &sr.values {
                all_min = all_min.min(v);
                all_max = all_max.max(v);
            }
        }
        let y_min = self.spec.y_min.unwrap_or(all_min);
        let y_max = self.spec.y_max.unwrap_or_else(|| nice_axis_max(all_max));
        let y_span = (y_max - y_min).max(1e-6);

        let axis_l = 88.0 * scale;
        let pad_r = 210.0 * scale;
        let top_pad = 24.0 * scale;
        let bot_h = 48.0 * scale;
        let cx = px + axis_l;
        let cw = (pw - axis_l - pad_r).max(80.0);
        let cy = py + top_pad;
        let ch = (ph - top_pad - bot_h).max(60.0);
        let base_y = cy + ch;

        // Horizontal Y grid
        let tick_sz = 16.5 * scale;
        for g in 0..=4 {
            let frac = (g as f32) / 4.0;
            let gy = base_y - ch * frac;
            if g == 0 {
                surface.fill_rect(cx, gy, cw, 1.8 * scale, self.palette.grid_line.with_opacity(op));
            } else {
                draw_dashed_line(surface, cx, gy, cx + cw, gy, 1.0, self.palette.grid_line.with_opacity(op), scale);
            }
            let tv = y_min + y_span * (frac as f64);
            let ts = format_market_number(tv, 0, pre, suf, &self.market);
            surface.draw_text(
                te,
                &ts,
                px,
                gy - tick_sz * 0.6,
                axis_l - 14.0 * scale,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: tick_sz,
                    line_height_px: tick_sz * 1.2,
                    weight: 600,
                    color: self.palette.text_muted.with_opacity(op),
                    align: Some(Align::Right),
                },
                None,
            );
        }

        // X labels
        let step_lbl = (n_pts / 8).max(1);
        for (i, lbl) in x_labels.iter().enumerate() {
            if i % step_lbl != 0 && i + 1 != n_pts {
                continue;
            }
            let x_pos = cx + cw * ((i as f32) / ((n_pts - 1) as f32));
            surface.draw_text(
                te,
                lbl,
                x_pos - 60.0 * scale,
                base_y + 12.0 * scale,
                120.0 * scale,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: tick_sz,
                    line_height_px: tick_sz * 1.2,
                    weight: 700,
                    color: self.palette.text_main.with_opacity(op),
                    align: Some(Align::Center),
                },
                None,
            );
        }

        let p_draw = ease_out_cubic(prog);
        let exact_pos = p_draw * ((n_pts - 1) as f64);
        let full_idx = exact_pos.floor() as usize;
        let frac = exact_pos - (full_idx as f64);

        // Milestones
        for ms in &self.spec.milestones {
            let target_s = match &ms.x {
                Value::String(s) => s.clone(),
                Value::Number(num) => num.to_string(),
                _ => String::new(),
            };
            if let Some(m_idx) = x_labels.iter().position(|l| l == &target_s) {
                if exact_pos >= (m_idx as f64) {
                    let mx = cx + cw * ((m_idx as f32) / ((n_pts - 1) as f32));
                    let m_col = Rgba::from_hex(&ms.color)
                        .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)))
                        .unwrap_or(Rgba::rgb(0xC8, 0x4B, 0x31));
                    draw_dashed_line(surface, mx, cy, mx, base_y, 2.0, m_col.with_opacity(op), scale);
                    if !ms.label.trim().is_empty() {
                        let m_st = TextStyle {
                            role: FontRole::Mono,
                            size_px: 15.0 * scale,
                            line_height_px: 19.0 * scale,
                            weight: 800,
                            color: Rgba::rgb(255, 255, 255).with_opacity(op),
                            align: None,
                        };
                        let mb = RenderSurface::measure_text(te, &ms.label, 220.0 * scale, m_st);
                        let bw = mb.width + 18.0 * scale;
                        let bh = mb.height + 10.0 * scale;
                        surface.fill_rounded_rect(mx - bw * 0.5, cy, bw, bh, 3.0 * scale, m_col.with_opacity(op));
                        surface.draw_text(te, &ms.label, mx - bw * 0.5 + 9.0 * scale, cy + 5.0 * scale, 220.0 * scale, m_st, None);
                    }
                }
            }
        }

        // Series polylines + primary area gradient + endpoint pill
        for (s_idx, sr) in self.spec.series.iter().enumerate() {
            if sr.values.is_empty() {
                continue;
            }
            let col = Rgba::from_hex(&sr.color)
                .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)))
                .unwrap_or(self.palette.series_colors[s_idx % self.palette.series_colors.len()]);
            let mut pts: Vec<(f32, f32, f64)> = Vec::new();

            for i in 0..n_pts.min(sr.values.len()) {
                if i <= full_idx {
                    let xv = cx + cw * ((i as f32) / ((n_pts - 1) as f32));
                    let yv = base_y - ch * (((sr.values[i] - y_min) / y_span).clamp(0.0, 1.0) as f32);
                    pts.push((xv, yv, sr.values[i]));
                } else if i == full_idx + 1 && frac > 0.005 {
                    let interp = sr.values[full_idx] + (sr.values[i] - sr.values[full_idx]) * frac;
                    let xv = cx + cw * ((exact_pos as f32) / ((n_pts - 1) as f32));
                    let yv = base_y - ch * (((interp - y_min) / y_span).clamp(0.0, 1.0) as f32);
                    pts.push((xv, yv, interp));
                }
            }

            if pts.len() >= 2 {
                if s_idx == 0 {
                    let mut apb = PathBuilder::new();
                    apb.move_to(pts[0].0, base_y);
                    for &(x, y, _) in &pts {
                        apb.line_to(x, y);
                    }
                    apb.line_to(pts[pts.len() - 1].0, base_y);
                    apb.close();
                    if let Some(apath) = apb.finish() {
                        if let Some(shader) = LinearGradient::new(
                            Point::from_xy(0.0, cy),
                            Point::from_xy(0.0, base_y),
                            vec![
                                GradientStop::new(0.0, SkColor::from_rgba8(col.r, col.g, col.b, (72.0 * op) as u8)),
                                GradientStop::new(1.0, SkColor::from_rgba8(col.r, col.g, col.b, 2)),
                            ],
                            SpreadMode::Pad,
                            Transform::identity(),
                        ) {
                            let mut paint = Paint::default();
                            paint.shader = shader;
                            surface
                                .pixmap
                                .fill_path(&apath, &paint, FillRule::Winding, Transform::identity(), None);
                        }
                    }
                }

                let mut lpb = PathBuilder::new();
                for (i, &(x, y, _)) in pts.iter().enumerate() {
                    if i == 0 {
                        lpb.move_to(x, y);
                    } else {
                        lpb.line_to(x, y);
                    }
                }
                if let Some(lpath) = lpb.finish() {
                    let mut paint = Paint::default();
                    paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, (255.0 * op) as u8));
                    paint.anti_alias = true;
                    let mut stroke = Stroke::default();
                    stroke.width = (5.0 * scale).max(2.5);
                    stroke.line_cap = LineCap::Round;
                    stroke.line_join = LineJoin::Round;
                    surface
                        .pixmap
                        .stroke_path(&lpath, &paint, &stroke, Transform::identity(), None);
                }
            }

            if let Some(&(lx, ly, lv)) = pts.last() {
                surface.fill_rounded_rect(
                    lx - 6.0 * scale,
                    ly - 6.0 * scale,
                    12.0 * scale,
                    12.0 * scale,
                    6.0 * scale,
                    col.with_opacity(op),
                );
                let s_name = if !sr.name.trim().is_empty() {
                    format!("{} · ", sr.name.trim())
                } else {
                    String::new()
                };
                let pill_txt = format!("{s_name}{}", format_market_number(lv, dec, pre, suf, &self.market));
                let p_st = TextStyle {
                    role: FontRole::Mono,
                    size_px: 17.5 * scale,
                    line_height_px: 22.0 * scale,
                    weight: 800,
                    color: Rgba::rgb(255, 255, 255).with_opacity(op),
                    align: None,
                };
                let pb_box = RenderSurface::measure_text(te, &pill_txt, pad_r + 20.0 * scale, p_st);
                let bw = pb_box.width + 20.0 * scale;
                let bh = pb_box.height + 10.0 * scale;
                let px_pill = (lx + 12.0 * scale).min(px + pw - bw);
                let py_pill = (ly - bh * 0.5).clamp(py, (base_y - bh).max(py));
                surface.fill_rounded_rect(px_pill, py_pill, bw, bh, 3.0 * scale, col.with_opacity(op));
                surface.draw_text(
                    te,
                    &pill_txt,
                    px_pill + 10.0 * scale,
                    py_pill + 5.0 * scale,
                    pad_r + 20.0 * scale,
                    p_st,
                    None,
                );
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_donut_chart(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        px: f32,
        py: f32,
        pw: f32,
        ph: f32,
        prog: f64,
        op: f32,
        scale: f32,
        is_wide: bool,
    ) {
        let items = self.resolved_items();
        if items.is_empty() {
            return;
        }
        let dec = self.spec.decimals.unwrap_or(1);
        let pre = &self.spec.prefix;
        let suf = self.effective_suffix();
        let total: f64 = items.iter().map(|it| it.1.max(0.0)).sum::<f64>().max(1e-6);
        let sweep_prog = ease_out_quart(prog);

        let (cx, cy, r_outer) = if is_wide {
            let r = (ph * 0.43).min(pw * 0.24).max(40.0);
            (px + pw * 0.34, py + ph * 0.50, r)
        } else {
            let r = (pw * 0.34).min(ph * 0.28).max(40.0);
            (px + pw * 0.50, py + ph * 0.36, r)
        };
        let r_inner = r_outer * 0.64;
        let ring_w = (r_outer - r_inner).max(8.0);
        let r_mid = 0.5 * (r_outer + r_inner);

        // Background track ring
        draw_arc_stroke(
            &mut surface.pixmap,
            cx,
            cy,
            r_mid,
            -PI * 0.5,
            2.0 * PI,
            ring_w,
            self.palette.grid_line.with_opacity(op),
        );

        let max_angle = (2.0 * PI) * (sweep_prog as f32);
        let gap_rad = if items.len() > 1 { 0.024_f32 } else { 0.0 };
        let mut cur_ang = 0.0_f32;

        for (i, (_, val, custom_col, _)) in items.iter().enumerate() {
            let span = (((*val).max(0.0) / total) as f32) * 2.0 * PI;
            let visible_span = (max_angle - cur_ang).clamp(0.0, span);
            if visible_span > gap_rad * 0.5 {
                let col = custom_col
                    .unwrap_or(self.palette.series_colors[i % self.palette.series_colors.len()])
                    .with_opacity(op);
                draw_arc_stroke(
                    &mut surface.pixmap,
                    cx,
                    cy,
                    r_mid,
                    -PI * 0.5 + cur_ang + gap_rad * 0.5,
                    (visible_span - gap_rad).max(0.005),
                    ring_w,
                    col,
                );
            }
            cur_ang += span;
        }

        // Center KPI inside donut
        if !self.spec.center_value.trim().is_empty() || !self.spec.center_label.trim().is_empty() {
            let cv_sz = (r_inner * 0.42).clamp(16.0 * scale, 52.0 * scale);
            let cl_sz = (r_inner * 0.18).clamp(11.0 * scale, 18.0 * scale);
            let cv_box = surface.draw_text(
                te,
                &self.spec.center_value,
                cx - r_inner * 0.88,
                cy - cv_sz * 0.72,
                r_inner * 1.76,
                TextStyle {
                    role: FontRole::Sans,
                    size_px: cv_sz,
                    line_height_px: cv_sz * 1.08,
                    weight: 900,
                    color: self.palette.text_main.with_opacity(op),
                    align: Some(Align::Center),
                },
                None,
            );
            if !self.spec.center_label.trim().is_empty() {
                surface.draw_text(
                    te,
                    &self.spec.center_label.to_uppercase(),
                    cx - r_inner * 0.88,
                    cy - cv_sz * 0.72 + cv_box.height + 4.0 * scale,
                    r_inner * 1.76,
                    TextStyle {
                        role: FontRole::Mono,
                        size_px: cl_sz,
                        line_height_px: cl_sz * 1.2,
                        weight: 700,
                        color: self.palette.text_muted.with_opacity(op),
                        align: Some(Align::Center),
                    },
                    None,
                );
            }
        }

        // Clean Editorial Legend Table (right side for 16:9, below ring for 9:16)
        let (leg_x, mut leg_y, leg_w) = if is_wide {
            let lx = px + pw * 0.62;
            let row_step = 48.0 * scale;
            let tot_h = (items.len().min(6) as f32) * row_step;
            (lx, py + ((ph - tot_h) * 0.5).max(8.0), pw * 0.36)
        } else {
            (px + 20.0 * scale, py + ph * 0.68, pw - 40.0 * scale)
        };
        let l_sz = (if is_wide { 21.0 } else { 22.0 }) * scale;
        for (i, (lbl, val, custom_col, _)) in items.iter().take(6).enumerate() {
            let col = custom_col
                .unwrap_or(self.palette.series_colors[i % self.palette.series_colors.len()])
                .with_opacity(op);
            surface.fill_rounded_rect(leg_x, leg_y + 5.0 * scale, 16.0 * scale, 16.0 * scale, 2.0 * scale, col);
            surface.draw_text(
                te,
                lbl,
                leg_x + 28.0 * scale,
                leg_y,
                leg_w * 0.65,
                TextStyle {
                    role: FontRole::Sans,
                    size_px: l_sz,
                    line_height_px: l_sz * 1.25,
                    weight: 700,
                    color: self.palette.text_main.with_opacity(op),
                    align: None,
                },
                None,
            );
            let val_s = format_market_number((*val) * sweep_prog, dec, pre, suf, &self.market);
            surface.draw_text(
                te,
                &val_s,
                leg_x,
                leg_y,
                leg_w,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: l_sz,
                    line_height_px: l_sz * 1.25,
                    weight: 800,
                    color: col,
                    align: Some(Align::Right),
                },
                None,
            );
            leg_y += 46.0 * scale;
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_sankey_chart(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        px: f32,
        py: f32,
        pw: f32,
        ph: f32,
        prog: f64,
        op: f32,
        scale: f32,
    ) {
        if self.spec.links.is_empty() {
            return;
        }
        let dec = self.spec.decimals.unwrap_or(1);
        let pre = &self.spec.prefix;
        let suf = self.effective_suffix();

        // Collect unique node names preserving declared order
        let mut node_names: Vec<String> = self.spec.nodes.iter().map(|n| n.name.clone()).collect();
        for lk in &self.spec.links {
            if !node_names.contains(&lk.source) {
                node_names.push(lk.source.clone());
            }
            if !node_names.contains(&lk.target) {
                node_names.push(lk.target.clone());
            }
        }
        let n_nodes = node_names.len();
        if n_nodes < 2 {
            return;
        }
        let idx_map: HashMap<&str, usize> = node_names
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();

        // Assign topological column depths (`0..max_col`)
        let mut col_of = vec![0_usize; n_nodes];
        for _ in 0..n_nodes.min(6) {
            for lk in &self.spec.links {
                if let (Some(&u), Some(&v)) = (idx_map.get(lk.source.as_str()), idx_map.get(lk.target.as_str())) {
                    if u != v && col_of[v] <= col_of[u] {
                        col_of[v] = (col_of[u] + 1).min(4);
                    }
                }
            }
        }
        let max_col = col_of.iter().copied().max().unwrap_or(1).max(1);

        let mut in_sum = vec![0.0_f64; n_nodes];
        let mut out_sum = vec![0.0_f64; n_nodes];
        for lk in &self.spec.links {
            let v = lk.value.max(0.01);
            if let Some(&u) = idx_map.get(lk.source.as_str()) {
                out_sum[u] += v;
            }
            if let Some(&t) = idx_map.get(lk.target.as_str()) {
                in_sum[t] += v;
            }
        }
        let node_val: Vec<f64> = (0..n_nodes).map(|i| in_sum[i].max(out_sum[i]).max(0.01)).collect();

        let node_w = 24.0 * scale;
        let label_reserve_r = 210.0 * scale;
        let usable_w = (pw - label_reserve_r - node_w).max(80.0);
        let gap_y = 18.0 * scale;

        let mut node_rects = vec![(0.0_f32, 0.0_f32, 0.0_f32, Rgba::rgb(120, 120, 120)); n_nodes];
        for c in 0..=max_col {
            let members: Vec<usize> = (0..n_nodes).filter(|&i| col_of[i] == c).collect();
            if members.is_empty() {
                continue;
            }
            let col_tot: f64 = members.iter().map(|&i| node_val[i]).sum::<f64>().max(1e-6);
            let avail_h = (ph - gap_y * ((members.len().saturating_sub(1)) as f32)).max(40.0);
            let nx = px + usable_w * ((c as f32) / (max_col as f32));
            let mut cy = py;
            for &ni in &members {
                let nh = (((node_val[ni] / col_tot) as f32) * avail_h).max(12.0 * scale);
                let declared_col = self
                    .spec
                    .nodes
                    .iter()
                    .find(|nd| nd.name == node_names[ni])
                    .and_then(|nd| Rgba::from_hex(&nd.color))
                    .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)));
                let col = declared_col
                    .unwrap_or(self.palette.series_colors[ni % self.palette.series_colors.len()]);
                node_rects[ni] = (nx, cy, nh, col);
                cy += nh + gap_y;
            }
        }

        // Draw cubic Bezier flow ribbons
        let p_flow = ease_out_cubic(prog) as f32;
        let mut out_off = vec![0.0_f32; n_nodes];
        let mut in_off = vec![0.0_f32; n_nodes];

        for lk in &self.spec.links {
            let (Some(&u), Some(&v)) = (idx_map.get(lk.source.as_str()), idx_map.get(lk.target.as_str())) else {
                continue;
            };
            let val = lk.value.max(0.01);
            let (ux, uy, uh, ucol) = node_rects[u];
            let (vx, vy, vh, _) = node_rects[v];
            let thick_u = ((val / node_val[u]) as f32 * uh).max(3.0 * scale) * p_flow;
            let thick_v = ((val / node_val[v]) as f32 * vh).max(3.0 * scale) * p_flow;

            let y0_top = uy + out_off[u];
            let y1_top = vy + in_off[v];
            out_off[u] += (val / node_val[u]) as f32 * uh;
            in_off[v] += (val / node_val[v]) as f32 * vh;

            let x0 = ux + node_w;
            let x1 = vx;
            if x1 > x0 + 2.0 && thick_u > 0.5 {
                let mid_x = x0 + (x1 - x0) * 0.5;
                let mut pb = PathBuilder::new();
                pb.move_to(x0, y0_top);
                pb.cubic_to(mid_x, y0_top, mid_x, y1_top, x1, y1_top);
                pb.line_to(x1, y1_top + thick_v);
                pb.cubic_to(mid_x, y1_top + thick_v, mid_x, y0_top + thick_u, x0, y0_top + thick_u);
                pb.close();
                if let Some(rpath) = pb.finish() {
                    let mut paint = Paint::default();
                    let rib_a = ((0.14 + 0.38 * p_flow) * 255.0 * op).round() as u8;
                    paint.set_color(SkColor::from_rgba8(ucol.r, ucol.g, ucol.b, rib_a));
                    paint.anti_alias = true;
                    surface
                        .pixmap
                        .fill_path(&rpath, &paint, FillRule::Winding, Transform::identity(), None);
                }
            }
        }

        // Draw node bars & labels
        let lbl_sz = 18.0 * scale;
        for i in 0..n_nodes {
            let (nx, ny, nh, ncol) = node_rects[i];
            surface.fill_rounded_rect(nx, ny, node_w, nh, 3.0 * scale, ncol.with_opacity(op));
            let txt = format!(
                "{} ({})",
                node_names[i],
                format_market_number(node_val[i] * (p_flow as f64), dec, pre, suf, &self.market)
            );
            surface.draw_text(
                te,
                &txt,
                nx + node_w + 10.0 * scale,
                ny + (nh - lbl_sz * 1.2) * 0.5,
                label_reserve_r + 30.0 * scale,
                TextStyle {
                    role: FontRole::Sans,
                    size_px: lbl_sz,
                    line_height_px: lbl_sz * 1.2,
                    weight: 800,
                    color: self.palette.text_main.with_opacity(op),
                    align: None,
                },
                None,
            );
        }
    }
}

fn draw_dashed_line(
    surface: &mut RenderSurface,
    x0: f32,
    y0: f32,
    x1: f32,
    y1: f32,
    width: f32,
    col: Rgba,
    scale: f32,
) {
    let mut pb = PathBuilder::new();
    pb.move_to(x0, y0);
    pb.line_to(x1, y1);
    if let Some(path) = pb.finish() {
        let mut paint = Paint::default();
        paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, col.a));
        paint.anti_alias = true;
        let mut stroke = Stroke::default();
        stroke.width = (width * scale).max(0.8);
        stroke.dash = StrokeDash::new(vec![6.0 * scale, 5.0 * scale], 0.0);
        surface
            .pixmap
            .stroke_path(&path, &paint, &stroke, Transform::identity(), None);
    }
}

fn draw_arc_stroke(
    pixmap: &mut tiny_skia::Pixmap,
    cx: f32,
    cy: f32,
    r: f32,
    start_rad: f32,
    sweep_rad: f32,
    stroke_w: f32,
    col: Rgba,
) {
    if sweep_rad <= 0.002 || col.a == 0 {
        return;
    }
    let steps = ((sweep_rad.abs() / 0.08).ceil() as usize).clamp(4, 96);
    let mut pb = PathBuilder::new();
    for i in 0..=steps {
        let a = start_rad + sweep_rad * ((i as f32) / (steps as f32));
        let x = cx + r * a.cos();
        let y = cy + r * a.sin();
        if i == 0 {
            pb.move_to(x, y);
        } else {
            pb.line_to(x, y);
        }
    }
    if let Some(path) = pb.finish() {
        let mut paint = Paint::default();
        paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, col.a));
        paint.anti_alias = true;
        let mut stroke = Stroke::default();
        stroke.width = stroke_w;
        stroke.line_cap = LineCap::Butt;
        pixmap.stroke_path(&path, &paint, &stroke, Transform::identity(), None);
    }
}

// ---------------------------------------------------------------------------
// Public CLI Runners (`chart-still`, `chart-render`, `chart-raw`)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ChartRenderResult {
    pub ok: bool,
    pub output_path: String,
    pub mode: String,
    pub width: u32,
    pub height: u32,
    pub frames_rendered: u32,
    pub elapsed_ms: f64,
    pub effective_fps: f64,
}

pub fn render_chart_still_png(
    raw_spec: &Value,
    progress: f64,
    width: u32,
    height: u32,
    out_png: &Path,
    fonts_dir: Option<&Path>,
) -> Result<ChartRenderResult, String> {
    let t0 = Instant::now();
    let chart = PreparedChart::build(raw_spec)?;
    let font_db = shared_font_db(fonts_dir, text_needs_cjk_fonts(&raw_spec.to_string()));
    let mut surf = RenderSurface::new(width, height);
    let mut te = TextEngine::new(&font_db);
    let rgba = chart.render_frame_rgba(&mut surf, &mut te, progress.clamp(0.0, 1.0), 1.5, 4.0, 0);

    if let Some(parent) = out_png.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let file = File::create(out_png).map_err(|e| e.to_string())?;
    let mut enc = png::Encoder::new(BufWriter::new(file), width, height);
    enc.set_color(png::ColorType::Rgba);
    enc.set_depth(png::BitDepth::Eight);
    enc.set_compression(png::Compression::Fast);
    let mut w = enc.write_header().map_err(|e| e.to_string())?;
    w.write_image_data(&rgba).map_err(|e| e.to_string())?;

    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    Ok(ChartRenderResult {
        ok: true,
        output_path: out_png.to_string_lossy().to_string(),
        mode: chart.mode,
        width,
        height,
        frames_rendered: 1,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (1000.0 / ms.max(0.1) * 100.0).round() / 100.0,
    })
}

pub fn render_chart_video_or_raw(
    raw_spec: &Value,
    duration_sec: f64,
    fps: u32,
    width: u32,
    height: u32,
    shutter_angle_deg: f64,
    shutter_samples: usize,
    out_media: Option<&Path>,
    raw_stdout: bool,
    fonts_dir: Option<&Path>,
) -> Result<ChartRenderResult, String> {
    let t0 = Instant::now();
    let w = width.max(64) & !1;
    let h = height.max(64) & !1;
    let fps_val = fps.max(1);
    let dur = duration_sec.max(0.5);
    let total_frames = if raw_stdout {
        ((dur * (fps_val as f64)).ceil() as u32 + 2).max(2)
    } else {
        (dur * (fps_val as f64)).round().max(15.0) as u32
    };

    let chart = Arc::new(PreparedChart::build(raw_spec)?);
    let anim_dur = chart
        .spec
        .anim_duration_sec
        .unwrap_or(1.85)
        .max(0.8)
        .min((dur - 0.35).max(0.8));
    let font_db = shared_font_db(fonts_dir, text_needs_cjk_fonts(&raw_spec.to_string()));

    let samples = if shutter_angle_deg <= 1.0 {
        1
    } else {
        shutter_samples.clamp(1, 6)
    };
    let shutter_span = (shutter_angle_deg / 360.0).clamp(0.0, 1.0);

    let mut ff_child = if let Some(out_p) = out_media {
        if let Some(parent) = out_p.parent() {
            std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let is_webm = out_p
            .extension()
            .and_then(|e| e.to_str())
            .map(|e| e.eq_ignore_ascii_case("webm"))
            .unwrap_or(false);
        let mut args: Vec<String> = vec![
            "-y".into(),
            "-hide_banner".into(),
            "-loglevel".into(),
            "error".into(),
            "-f".into(),
            "rawvideo".into(),
            "-pix_fmt".into(),
            "rgba".into(),
            "-s".into(),
            format!("{w}x{h}"),
            "-r".into(),
            fps_val.to_string(),
            "-i".into(),
            "pipe:0".into(),
            "-an".into(),
        ];
        if is_webm {
            args.extend([
                "-c:v".into(),
                "libvpx-vp9".into(),
                "-pix_fmt".into(),
                "yuva420p".into(),
                "-b:v".into(),
                "0".into(),
                "-crf".into(),
                "18".into(),
                "-auto-alt-ref".into(),
                "0".into(),
            ]);
        } else {
            args.extend([
                "-vf".into(),
                "setsar=1,scale=in_range=full:out_range=tv,format=yuv420p".into(),
                "-color_range".into(),
                "tv".into(),
                "-c:v".into(),
                "libx264".into(),
                "-preset".into(),
                "fast".into(),
                "-crf".into(),
                "16".into(),
                "-g".into(),
                fps_val.to_string(),
                "-video_track_timescale".into(),
                "30000".into(),
                "-movflags".into(),
                "+faststart".into(),
            ]);
        }
        args.push(out_p.to_string_lossy().to_string());
        Some(
            Command::new("ffmpeg")
                .args(&args)
                .stdin(Stdio::piped())
                .stderr(Stdio::piped())
                .spawn()
                .map_err(|e| format!("Failed spawning ffmpeg for chart-render: {e}"))?,
        )
    } else {
        None
    };

    let mut stdout_lock = if raw_stdout {
        Some(std::io::stdout().lock())
    } else {
        None
    };

    let batch_size: u32 = 16;
    let mut batch_start = 0_u32;
    while batch_start < total_frames {
        let batch_end = (batch_start + batch_size).min(total_frames);
        let indices: Vec<u32> = (batch_start..batch_end).collect();

        let frames: Vec<Vec<u8>> = indices
            .into_par_iter()
            .map(|f_idx| {
                let mut surf = RenderSurface::new(w, h);
                let mut te = TextEngine::new(&font_db);
                let base_t = (f_idx as f64) / (fps_val as f64);
                let active_samples = if base_t >= anim_dur && base_t <= dur - 0.30 {
                    1
                } else {
                    samples
                };
                if active_samples == 1 {
                    let pr = (base_t / anim_dur).clamp(0.0, 1.0);
                    chart.render_frame_rgba(&mut surf, &mut te, pr, base_t, dur, f_idx)
                } else {
                    let mut subs = Vec::with_capacity(active_samples);
                    for s_i in 0..active_samples {
                        let frac = ((s_i as f64) + 0.5) / (active_samples as f64);
                        let sub_t = ((f_idx as f64) + frac * shutter_span) / (fps_val as f64);
                        let pr = (sub_t / anim_dur).clamp(0.0, 1.0);
                        subs.push(chart.render_frame_rgba(&mut surf, &mut te, pr, sub_t, dur, f_idx));
                    }
                    blend_subframes_linear_light(&subs)
                }
            })
            .collect();

        for rgba in &frames {
            if let Some(ref mut child) = ff_child {
                if let Some(ref mut stdin) = child.stdin {
                    let _ = stdin.write_all(rgba);
                }
            }
            if let Some(ref mut out_l) = stdout_lock {
                out_l
                    .write_all(rgba)
                    .map_err(|e| format!("Broken chart raw stdout pipe: {e}"))?;
            }
        }
        batch_start = batch_end;
    }

    if let Some(mut child) = ff_child {
        drop(child.stdin.take());
        let out = child.wait_with_output().map_err(|e| e.to_string())?;
        if !out.status.success() {
            return Err(format!(
                "FFmpeg chart encode failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            ));
        }
    }
    if let Some(mut out_l) = stdout_lock {
        let _ = out_l.flush();
    }

    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    let eff_fps = (total_frames as f64) / (ms / 1000.0).max(1e-6);
    Ok(ChartRenderResult {
        ok: true,
        output_path: out_media
            .map(|p| p.to_string_lossy().to_string())
            .unwrap_or_else(|| "pipe:1".to_string()),
        mode: chart.mode.clone(),
        width: w,
        height: h,
        frames_rendered: total_frames,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (eff_fps * 100.0).round() / 100.0,
    })
}
