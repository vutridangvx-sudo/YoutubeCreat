//! Zero-Browser Broadcast RGBA Tactical & Editorial Overlays (`overlays.rs`).
//!
//! Renders the 4 core transparent RGBA overlays floating over live B-roll
//! (`spec_counter`, `versus_split` / `floating_column_arc`, `reticle_stat` / `vexr_stat`,
//! `dossier_highlight`) in pure Rust (`tiny-skia` + `cosmic-text` + `rayon`) with
//! true 8-bit straight RGBA alpha, Japanese telop rail clearance, and 180° Motion Blur.

use crate::canvas::{
    FontRole, RenderSurface, TextEngine, TextStyle, shared_font_db, text_needs_cjk_fonts,
};
use crate::charts::format_market_number;
use crate::math::{Rgba, blend_subframes_linear_light};
use cosmic_text::Align;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::Arc;
use std::time::Instant;
use tiny_skia::{
    Color as SkColor, FillRule, GradientStop, LineCap, LinearGradient, Paint, PathBuilder, Point,
    SpreadMode, Stroke, StrokeDash, Transform,
};

pub const SUPPORTED_OVERLAY_MODES: &[&str] = &[
    "spec_counter",
    "versus_split",
    "floating_column_arc",
    "reticle_stat",
    "vexr_stat",
    "dossier_highlight",
];

#[derive(Clone, Debug, Default, Deserialize)]
pub struct KineticOverlaySpec {
    #[serde(default)]
    pub mode: String,
    #[serde(rename = "type", default)]
    pub overlay_type: String,
    #[serde(default)]
    pub theme: String,
    #[serde(default)]
    pub target_market: String,
    #[serde(default)]
    pub lang: String,
    #[serde(default)]
    pub accent_rgb: Option<[u8; 3]>,
    #[serde(default)]
    pub accent_hex: String,
    #[serde(default)]
    pub accent: String,
    // `spec_counter` / `reticle_stat`
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub headline: String,
    #[serde(default)]
    pub sublabel: String,
    #[serde(default)]
    pub sub: String,
    #[serde(default)]
    pub subtitle: String,
    #[serde(default)]
    pub target_value: Option<f64>,
    #[serde(default)]
    pub decimals: Option<usize>,
    #[serde(default)]
    pub prefix: String,
    #[serde(default)]
    pub suffix: String,
    #[serde(default)]
    pub display_text: String,
    #[serde(default)]
    pub text: String,
    // `versus_split` / `floating_column_arc`
    #[serde(default)]
    pub kicker: String,
    #[serde(default)]
    pub left_tag: String,
    #[serde(default)]
    pub right_tag: String,
    #[serde(default)]
    pub left_val: Option<f64>,
    #[serde(default)]
    pub right_val: Option<f64>,
    #[serde(default)]
    pub left_decimals: Option<usize>,
    #[serde(default)]
    pub right_decimals: Option<usize>,
    #[serde(default)]
    pub left_prefix: String,
    #[serde(default)]
    pub left_suffix: String,
    #[serde(default)]
    pub right_prefix: String,
    #[serde(default)]
    pub right_suffix: String,
    #[serde(default)]
    pub left_sub: String,
    #[serde(default)]
    pub right_sub: String,
    // `dossier_highlight`
    #[serde(default)]
    pub line1: String,
    #[serde(default)]
    pub highlight_line: String,
    #[serde(default)]
    pub line3: String,
    #[serde(default)]
    pub stamp: String,
    #[serde(default)]
    pub source: String,
}

#[inline]
fn ease_out_cubic(x: f64) -> f64 {
    let t = x.clamp(0.0, 1.0);
    1.0 - (1.0 - t).powi(3)
}

pub struct PreparedOverlay {
    pub spec: KineticOverlaySpec,
    pub mode: String,
    pub market: String,
    pub is_solid_card: bool,
    pub accent: Rgba,
}

impl PreparedOverlay {
    pub fn build(raw: &Value) -> Result<Self, String> {
        let spec: KineticOverlaySpec = serde_json::from_value(raw.clone())
            .map_err(|e| format!("Invalid KineticOverlaySpec: {e}"))?;
        let mode_raw = if !spec.mode.trim().is_empty() {
            spec.mode.trim()
        } else if !spec.overlay_type.trim().is_empty() {
            spec.overlay_type.trim()
        } else {
            "spec_counter"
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

        let theme_low = spec.theme.trim().to_ascii_lowercase();
        let is_solid_card = !theme_low.is_empty()
            && !matches!(
                theme_low.as_str(),
                "transparent_overlay" | "transparent" | "rgba_overlay"
            )
            && mode != "dossier_highlight";

        let default_accent = match mode.as_str() {
            "reticle_stat" | "vexr_stat" => Rgba::rgb(0x5B, 0x8D, 0xBE),
            _ => Rgba::rgb(0xD8, 0xA2, 0x3A),
        };
        let accent = if let Some([r, g, b]) = spec.accent_rgb {
            Rgba::rgb(r, g, b)
        } else if let Some(c) = Rgba::from_hex(&spec.accent_hex) {
            c
        } else if let Some(c) = Rgba::from_hex(&spec.accent) {
            c
        } else {
            default_accent
        }
        .sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31));

        Ok(Self {
            spec,
            mode,
            market,
            is_solid_card,
            accent,
        })
    }

    pub fn render_frame_rgba(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        t_sec: f64,
        total_dur: f64,
        frame_seed: u32,
    ) -> Vec<u8> {
        let w = surface.width();
        let h = surface.height();
        let wf = w as f32;
        let hf = h as f32;
        let is_vert = h > w;
        let scale = if is_vert {
            (wf / 1080.0).min(hf / 1920.0)
        } else {
            (wf / 1920.0).min(hf / 1080.0)
        }
        .max(0.35);

        if self.is_solid_card {
            surface.clear(Rgba::rgb(0x10, 0x13, 0x1A));
        } else {
            surface.clear(Rgba::new(0, 0, 0, 0));
        }

        let rem = (total_dur - t_sec).max(0.0);
        let fade_out = if rem < 0.24 {
            (rem / 0.24).clamp(0.0, 1.0) as f32
        } else {
            1.0
        };

        match self.mode.as_str() {
            "versus_split" | "floating_column_arc" => {
                self.draw_versus_split(surface, te, t_sec, fade_out, scale, is_vert);
            }
            "dossier_highlight" => {
                self.draw_dossier_highlight(surface, te, t_sec, fade_out, scale, is_vert);
            }
            "reticle_stat" | "vexr_stat" => {
                self.draw_stat_callout(surface, te, t_sec, fade_out, scale, is_vert, true);
            }
            _ => {
                self.draw_stat_callout(surface, te, t_sec, fade_out, scale, is_vert, false);
            }
        }

        let finish = if self.is_solid_card {
            crate::theme::BroadcastPalette::from_name(Some("tactile_doc_dark"))
        } else {
            crate::theme::BroadcastPalette::from_name(Some("transparent_overlay"))
        };
        surface.finalize_to_straight_rgba(&finish, frame_seed)
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_stat_callout(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        t_sec: f64,
        fade_out: f32,
        scale: f32,
        is_vert: bool,
        is_reticle: bool,
    ) {
        let wf = surface.width() as f32;
        let hf = surface.height() as f32;
        let p_in = ease_out_cubic(t_sec / 0.42) as f32;
        let p_val = ease_out_cubic(t_sec / 0.90);
        let op = (p_in * fade_out).clamp(0.0, 1.0);
        let dy = (1.0 - p_in) * 20.0 * scale;

        // Directional soft readability scrim over live B-roll when transparent
        if !self.is_solid_card
            && let Some(shader) = LinearGradient::new(
                Point::from_xy(0.0, if is_vert { 0.0 } else { hf * 0.5 }),
                Point::from_xy(if is_vert { 0.0 } else { wf * 0.72 }, if is_vert { hf * 0.56 } else { hf * 0.5 }),
                vec![
                    GradientStop::new(0.0, SkColor::from_rgba8(12, 15, 20, (185.0 * op) as u8)),
                    GradientStop::new(1.0, SkColor::from_rgba8(12, 15, 20, 0)),
                ],
                SpreadMode::Pad,
                Transform::identity(),
            ) {
                let paint = Paint {
                    shader,
                    ..Paint::default()
                };
                if let Some(rect) = tiny_skia::Rect::from_xywh(0.0, 0.0, wf, hf) {
                    surface
                        .pixmap
                        .fill_rect(rect, &paint, Transform::identity(), None);
                }
            }

        let label = if !self.spec.label.trim().is_empty() {
            self.spec.label.trim()
        } else {
            self.spec.title.trim()
        };
        let sub = if !self.spec.sublabel.trim().is_empty() {
            self.spec.sublabel.trim()
        } else if !self.spec.sub.trim().is_empty() {
            self.spec.sub.trim()
        } else {
            self.spec.subtitle.trim()
        };

        let hero_text = if is_reticle && !self.spec.display_text.trim().is_empty() {
            self.spec.display_text.trim().to_string()
        } else if is_reticle && !self.spec.text.trim().is_empty() {
            self.spec.text.trim().to_string()
        } else if let Some(tv) = self.spec.target_value {
            let cur = if is_reticle { tv } else { tv * p_val };
            format_market_number(
                cur,
                self.spec.decimals.unwrap_or(1),
                &self.spec.prefix,
                &self.spec.suffix,
                &self.market,
            )
        } else {
            self.spec.display_text.trim().to_string()
        };

        let k_sz = (if is_vert { 28.0 } else { 29.0 }) * scale;
        let n_sz = (if hero_text.chars().count() > 10 {
            96.0
        } else if is_vert {
            122.0
        } else {
            126.0
        }) * scale;
        let s_sz = (if is_vert { 31.0 } else { 33.0 }) * scale;

        let max_panel_w = if is_vert {
            wf - 170.0 * scale
        } else {
            (wf * 0.56).min(1040.0 * scale)
        };
        let inner_w = (max_panel_w - 72.0 * scale).max(120.0);

        let k_st = TextStyle {
            role: FontRole::Mono,
            size_px: k_sz,
            line_height_px: k_sz * 1.22,
            weight: 700,
            color: self.accent.with_opacity(op),
            align: None,
        };
        let n_st = TextStyle {
            role: FontRole::Sans,
            size_px: n_sz,
            line_height_px: n_sz * 1.04,
            weight: 900,
            color: Rgba::rgb(0xF8, 0xF6, 0xF0).with_opacity(op),
            align: None,
        };
        let s_st = TextStyle {
            role: FontRole::Sans,
            size_px: s_sz,
            line_height_px: s_sz * 1.3,
            weight: 500,
            color: Rgba::new(246, 244, 238, 228).with_opacity(op),
            align: None,
        };

        let kb = RenderSurface::measure_text(te, &label.to_uppercase(), inner_w, k_st);
        let nb = RenderSurface::measure_text(te, &hero_text, inner_w, n_st);
        let sb = RenderSurface::measure_text(te, sub, inner_w, s_st);

        let content_w = kb.width.max(nb.width).max(sb.width);
        let min_pw = (280.0 * scale).min(max_panel_w);
        let panel_w = (content_w + 76.0 * scale).clamp(min_pw, max_panel_w);
        let panel_h = 48.0 * scale
            + (if kb.height > 0.0 { kb.height + 10.0 * scale } else { 0.0 })
            + nb.height
            + (if sb.height > 0.0 { 14.0 * scale + sb.height } else { 0.0 });

        // Clear Japanese bottom telop rail (`y <= 810px` on 1080p when market == "ja")
        let bottom_margin = if self.market == "ja" && !is_vert {
            245.0 * scale
        } else {
            135.0 * scale
        };
        let (px, py) = if is_vert {
            let y_base = if self.is_solid_card {
                (hf - panel_h) * 0.44
            } else {
                225.0 * scale
            };
            (62.0 * scale, y_base + dy)
        } else {
            let y_base = if self.is_solid_card {
                (hf - panel_h) * 0.50
            } else {
                (hf - panel_h - bottom_margin).max(90.0 * scale)
            };
            (92.0 * scale, y_base + dy)
        };

        // Soft drop shadow + warm matte obsidian editorial plate (zero SaaS roundness)
        let hl_border = Rgba::new(237, 233, 223, (46.0 * op) as u8);
        surface.fill_rounded_rect(
            px + 5.0 * scale,
            py + 8.0 * scale,
            panel_w,
            panel_h,
            2.0 * scale,
            Rgba::new(0, 0, 0, (118.0 * op) as u8),
        );
        surface.fill_rounded_rect(
            px,
            py,
            panel_w,
            panel_h,
            2.0 * scale,
            Rgba::new(20, 20, 19, (232.0 * op) as u8),
        );
        surface.stroke_rect_borders(
            px,
            py,
            panel_w,
            panel_h,
            Some((1.0, hl_border)),
            Some((1.0, hl_border)),
            Some((1.0, hl_border)),
            Some(((5.5 * scale).max(3.0), self.accent.with_opacity(op))),
        );
        // Economist-style top-left masthead tick
        surface.fill_rect(
            px,
            py,
            (58.0 * scale).min(panel_w * 0.35),
            (3.5 * scale).max(2.0),
            self.accent.with_opacity(op),
        );

        if is_reticle {
            // Subtle top-right corner bracket marker (clean documentary precision)
            let br_len = 16.0 * scale;
            let br_col = self.accent.with_opacity(0.75 * op);
            surface.fill_rect(px + panel_w - br_len, py, br_len, 2.0 * scale, br_col);
            surface.fill_rect(px + panel_w - 2.0 * scale, py, 2.0 * scale, br_len, br_col);
        }

        let mut cy = py + 22.0 * scale;
        let tx = px + 34.0 * scale;
        if kb.height > 0.0 {
            surface.draw_text(te, &label.to_uppercase(), tx, cy, inner_w, k_st, None);
            cy += kb.height + 10.0 * scale;
        }
        surface.draw_text(te, &hero_text, tx, cy, inner_w, n_st, None);
        cy += nb.height + 14.0 * scale;
        if sb.height > 0.0 {
            surface.draw_text(te, sub, tx, cy, inner_w, s_st, None);
        }
    }

    fn draw_versus_split(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        t_sec: f64,
        fade_out: f32,
        scale: f32,
        is_vert: bool,
    ) {
        let wf = surface.width() as f32;
        let hf = surface.height() as f32;
        let p_in = ease_out_cubic(t_sec / 0.36) as f32;
        let p_l = ease_out_cubic((t_sec - 0.06) / 0.72) as f32;
        let p_r = ease_out_cubic((t_sec - 0.22) / 0.76) as f32;
        let p_arc = ease_out_cubic((t_sec - 0.55) / 0.55) as f32;
        let op = (p_in * fade_out).clamp(0.0, 1.0);

        let l_val = self.spec.left_val.unwrap_or(0.0);
        let r_val = self.spec.right_val.unwrap_or(0.0);
        let max_v = l_val.abs().max(r_val.abs()).max(1e-6) * 1.22;

        let (box_w, box_h) = if is_vert {
            (wf - 120.0 * scale, 780.0 * scale)
        } else {
            ((wf * 0.74).min(1380.0 * scale), 600.0 * scale)
        };
        let bx = (wf - box_w) * 0.5;
        let by = if is_vert {
            320.0 * scale
        } else if self.market == "ja" {
            ((hf - box_h) * 0.40).max(60.0 * scale)
        } else {
            (hf - box_h) * 0.5
        };

        // Warm obsidian editorial plate + Economist/FT short top-left masthead tag
        surface.fill_rounded_rect(
            bx,
            by,
            box_w,
            box_h,
            2.0 * scale,
            Rgba::new(20, 20, 19, (236.0 * op) as u8),
        );
        let hl = Rgba::new(237, 233, 223, (46.0 * op) as u8);
        surface.stroke_rect_borders(
            bx,
            by,
            box_w,
            box_h,
            Some(((1.5 * scale).max(1.0), self.accent.with_opacity(0.55 * op))),
            Some((1.0, hl)),
            Some((1.0, hl)),
            Some((1.0, hl)),
        );
        surface.fill_rect(
            bx + 40.0 * scale,
            by,
            72.0 * scale,
            (5.5 * scale).max(3.0),
            self.accent.with_opacity(op),
        );

        let def_kicker = match self.market.as_str() {
            "ja" => "データ比較",
            "pl" => "PORÓWNANIE DANYCH",
            "de" => "DATENVERGLEICH",
            "ko" => "데이터 비교",
            "vi" => "ĐỐI CHIẾU SỐ LIỆU",
            _ => "DATA COMPARISON",
        };
        let kicker = if !self.spec.kicker.trim().is_empty() {
            self.spec.kicker.trim()
        } else {
            def_kicker
        };
        let title = if !self.spec.title.trim().is_empty() {
            self.spec.title.trim()
        } else {
            self.spec.headline.trim()
        };

        let mut head_y = by + 26.0 * scale;
        let kb = surface.draw_text(
            te,
            &kicker.to_uppercase(),
            bx + 40.0 * scale,
            head_y,
            box_w - 80.0 * scale,
            TextStyle {
                role: FontRole::Mono,
                size_px: 18.0 * scale,
                line_height_px: 22.0 * scale,
                weight: 700,
                color: self.accent.with_opacity(op),
                align: None,
            },
            None,
        );
        head_y += kb.height + 6.0 * scale;
        if !title.is_empty() {
            let tb = surface.draw_text(
                te,
                title,
                bx + 40.0 * scale,
                head_y,
                box_w - 80.0 * scale,
                TextStyle {
                    role: FontRole::Sans,
                    size_px: 34.0 * scale,
                    line_height_px: 40.0 * scale,
                    weight: 900,
                    color: Rgba::rgb(0xF6, 0xF4, 0xEE).with_opacity(op),
                    align: None,
                },
                None,
            );
            head_y += tb.height + 12.0 * scale;
        }

        let base_y = by + box_h - 110.0 * scale;
        let max_col_h = (base_y - head_y - 74.0 * scale).max(90.0 * scale);
        let grid_sub = Rgba::new(237, 233, 223, (22.0 * op) as u8);
        for g in 1..=3 {
            let gy = base_y - max_col_h * ((g as f32) / 3.0);
            surface.fill_rect(bx + 48.0 * scale, gy, box_w - 96.0 * scale, 1.0, grid_sub);
        }
        surface.fill_rect(
            bx + 48.0 * scale,
            base_y,
            box_w - 96.0 * scale,
            (2.2 * scale).max(1.5),
            Rgba::new(237, 233, 223, (95.0 * op) as u8),
        );

        let col_w = (if is_vert { 175.0 } else { 216.0 }) * scale;
        let x1 = bx + box_w * 0.27 - col_w * 0.5;
        let x2 = bx + box_w * 0.73 - col_w * 0.5;

        let (l_col, r_col) = if l_val < 0.0 || r_val < 0.0 {
            (
                if l_val < 0.0 { Rgba::rgb(0xC8, 0x4B, 0x31) } else { self.accent },
                if r_val < 0.0 { Rgba::rgb(0xC8, 0x4B, 0x31) } else { self.accent },
            )
        } else if l_val >= r_val {
            (self.accent, Rgba::new(118, 128, 140, 228))
        } else {
            (Rgba::new(118, 128, 140, 228), self.accent)
        };

        let h1 = ((l_val.abs() / max_v) as f32) * max_col_h * p_l;
        let h2 = ((r_val.abs() / max_v) as f32) * max_col_h * p_r;

        surface.fill_rounded_rect(x1, base_y - h1, col_w, h1.max(3.0), 1.5 * scale, l_col.with_opacity(op));
        surface.fill_rounded_rect(x2, base_y - h2, col_w, h2.max(3.0), 1.5 * scale, r_col.with_opacity(op));

        let l_str = format_market_number(
            l_val * (p_l as f64),
            self.spec.left_decimals.unwrap_or(1),
            &self.spec.left_prefix,
            &self.spec.left_suffix,
            &self.market,
        );
        let r_str = format_market_number(
            r_val * (p_r as f64),
            self.spec.right_decimals.unwrap_or(1),
            &self.spec.right_prefix,
            &self.spec.right_suffix,
            &self.market,
        );

        let val_sz = 44.0 * scale;
        let slot_span = box_w * 0.44;
        surface.draw_text(
            te,
            &l_str,
            x1 + col_w * 0.5 - slot_span * 0.5,
            base_y - h1 - val_sz * 1.25,
            slot_span,
            TextStyle {
                role: FontRole::Sans,
                size_px: val_sz,
                line_height_px: val_sz * 1.15,
                weight: 900,
                color: l_col.with_opacity(op),
                align: Some(Align::Center),
            },
            None,
        );
        surface.draw_text(
            te,
            &r_str,
            x2 + col_w * 0.5 - slot_span * 0.5,
            base_y - h2 - val_sz * 1.25,
            slot_span,
            TextStyle {
                role: FontRole::Sans,
                size_px: val_sz,
                line_height_px: val_sz * 1.15,
                weight: 900,
                color: r_col.with_opacity(op),
                align: Some(Align::Center),
            },
            None,
        );

        // Bottom tags & sublabels
        for (cx_col, tag, sub_t) in [
            (x1 + col_w * 0.5, self.spec.left_tag.as_str(), self.spec.left_sub.as_str()),
            (x2 + col_w * 0.5, self.spec.right_tag.as_str(), self.spec.right_sub.as_str()),
        ] {
            let tb = surface.draw_text(
                te,
                &tag.to_uppercase(),
                cx_col - slot_span * 0.5,
                base_y + 14.0 * scale,
                slot_span,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: 20.0 * scale,
                    line_height_px: 24.0 * scale,
                    weight: 800,
                    color: Rgba::rgb(0xF2, 0xF0, 0xEA).with_opacity(op),
                    align: Some(Align::Center),
                },
                None,
            );
            if !sub_t.trim().is_empty() {
                surface.draw_text(
                    te,
                    sub_t,
                    cx_col - slot_span * 0.5,
                    base_y + 18.0 * scale + tb.height,
                    slot_span,
                    TextStyle {
                        role: FontRole::Sans,
                        size_px: 17.5 * scale,
                        line_height_px: 22.0 * scale,
                        weight: 500,
                        color: Rgba::new(190, 196, 205, 220).with_opacity(op),
                        align: Some(Align::Center),
                    },
                    None,
                );
            }
        }

        // Curved Multiplier Ratio Arc (`2.4×` / `×2,4`) when positive ratio >= 1.25
        if l_val > 0.0 && r_val > 0.0 && p_arc > 0.05 {
            let ratio = l_val.max(r_val) / l_val.min(r_val);
            if ratio >= 1.25 {
                let ratio_txt = if self.market == "vi" {
                    format!("×{:.1}", ratio).replace('.', ",")
                } else {
                    format!("{:.1}×", ratio)
                };
                let sx = x1 + col_w * 0.85;
                let sy = base_y - h1 - 24.0 * scale;
                let ex = x2 + col_w * 0.15;
                let ey = base_y - h2 - 24.0 * scale;
                let mx = 0.5 * (sx + ex);
                let my = sy.min(ey) - 48.0 * scale;

                let mut pb = PathBuilder::new();
                pb.move_to(sx, sy);
                pb.quad_to(mx, my, sx + (ex - sx) * p_arc, sy + (ey - sy) * p_arc);
                if let Some(apath) = pb.finish() {
                    let mut paint = Paint::default();
                    paint.set_color(SkColor::from_rgba8(
                        self.accent.r,
                        self.accent.g,
                        self.accent.b,
                        (220.0 * op * p_arc) as u8,
                    ));
                    paint.anti_alias = true;
                    let st = Stroke {
                        width: 2.8 * scale,
                        line_cap: LineCap::Round,
                        dash: StrokeDash::new(vec![7.0 * scale, 5.0 * scale], 0.0),
                        ..Stroke::default()
                    };
                    surface
                        .pixmap
                        .stroke_path(&apath, &paint, &st, Transform::identity(), None);
                }

                let badge_w = 96.0 * scale;
                let badge_h = 34.0 * scale;
                surface.fill_rounded_rect(
                    mx - badge_w * 0.5,
                    my - badge_h * 0.4,
                    badge_w,
                    badge_h,
                    3.0 * scale,
                    self.accent.with_opacity(op * p_arc),
                );
                surface.draw_text(
                    te,
                    &ratio_txt,
                    mx - badge_w * 0.5,
                    my - badge_h * 0.4 + 5.0 * scale,
                    badge_w,
                    TextStyle {
                        role: FontRole::Mono,
                        size_px: 20.0 * scale,
                        line_height_px: 24.0 * scale,
                        weight: 900,
                        color: Rgba::rgb(18, 20, 24).with_opacity(op * p_arc),
                        align: Some(Align::Center),
                    },
                    None,
                );
            }
        }
    }

    fn draw_dossier_highlight(
        &self,
        surface: &mut RenderSurface,
        te: &mut TextEngine,
        t_sec: f64,
        fade_out: f32,
        scale: f32,
        is_vert: bool,
    ) {
        let wf = surface.width() as f32;
        let hf = surface.height() as f32;
        let p_in = ease_out_cubic(t_sec / 0.28) as f32;
        let p_hl = ease_out_cubic((t_sec - 0.24) / 0.88) as f32;
        let op = (p_in * fade_out).clamp(0.0, 1.0);
        let dy = (1.0 - p_in) * 24.0 * scale;

        let theme_low = self.spec.theme.trim().to_ascii_lowercase();
        let dark_paper = matches!(
            theme_low.as_str(),
            "tactile_doc_dark" | "dark" | "dark_editorial"
        );
        let paper_bg = if dark_paper {
            Rgba::new(26, 25, 23, (246.0 * op) as u8)
        } else {
            Rgba::new(246, 241, 228, (250.0 * op) as u8)
        };
        let ink_main = if dark_paper {
            Rgba::rgb(237, 233, 223)
        } else {
            Rgba::rgb(24, 26, 30)
        };
        let rule_col = if dark_paper {
            Rgba::new(56, 53, 48, (180.0 * op) as u8)
        } else {
            Rgba::new(214, 208, 194, (200.0 * op) as u8)
        };
        let seal_col = if dark_paper {
            Rgba::rgb(216, 162, 58)
        } else {
            Rgba::rgb(184, 59, 46)
        };

        let cw = (if is_vert { 900.0 } else { 1080.0 }) * scale;
        let ch = (if is_vert { 430.0 } else { 410.0 }) * scale;
        let cx = (wf - cw) * 0.5;
        let cy = (if is_vert {
            580.0 * scale
        } else if self.market == "ja" {
            (hf - ch) * 0.42
        } else {
            (hf - ch) * 0.48
        }) + dy;

        // Soft shadow + organic deckled/torn archival sheet polygon
        surface.fill_rounded_rect(
            cx + 12.0 * scale,
            cy + 16.0 * scale,
            cw,
            ch,
            4.0 * scale,
            Rgba::new(0, 0, 0, (135.0 * op) as u8),
        );

        let mut pb = PathBuilder::new();
        let steps = 48_usize;
        for i in 0..=steps {
            let u = (i as f32) / (steps as f32);
            let x = cx + cw * u;
            let tear = ((u * 29.0).sin() * 3.2 + (u * 73.0 + 1.1).sin() * 1.8) * scale;
            let y = cy + 6.0 * scale + tear;
            if i == 0 {
                pb.move_to(x, y);
            } else {
                pb.line_to(x, y);
            }
        }
        for i in (0..=steps).rev() {
            let u = (i as f32) / (steps as f32);
            let x = cx + cw * u;
            let tear = ((u * 25.0 + 2.0).sin() * 3.2 + (u * 67.0).sin() * 1.8) * scale;
            let y = cy + ch - 6.0 * scale + tear;
            pb.line_to(x, y);
        }
        pb.close();
        if let Some(sheet_path) = pb.finish() {
            let mut paint = Paint::default();
            paint.set_color(SkColor::from_rgba8(
                paper_bg.r,
                paper_bg.g,
                paper_bg.b,
                paper_bg.a,
            ));
            paint.anti_alias = true;
            surface.pixmap.fill_path(
                &sheet_path,
                &paint,
                FillRule::Winding,
                Transform::identity(),
                None,
            );
        }

        // Subtle horizontal notebook/dossier ruled lines
        let mut ry = cy + 108.0 * scale;
        while ry < cy + ch - 28.0 * scale {
            surface.fill_rect(cx + 44.0 * scale, ry, cw - 88.0 * scale, 1.0, rule_col);
            ry += 56.0 * scale;
        }

        let def_kicker = match self.market.as_str() {
            "ja" => "一次資料ファイル",
            "pl" => "AKTA DANYCH",
            "de" => "DATENAKTE",
            "ko" => "원본 자료 파일",
            "vi" => "HỒ SƠ DỮ LIỆU",
            _ => "DATA DOSSIER",
        };
        let kicker = if !self.spec.kicker.trim().is_empty() {
            self.spec.kicker.trim()
        } else if !self.spec.title.trim().is_empty() {
            self.spec.title.trim()
        } else {
            def_kicker
        };

        surface.fill_rounded_rect(
            cx + 48.0 * scale,
            cy + 40.0 * scale,
            14.0 * scale,
            14.0 * scale,
            7.0 * scale,
            seal_col.with_opacity(op),
        );
        surface.draw_text(
            te,
            &kicker.to_uppercase(),
            cx + 74.0 * scale,
            cy + 34.0 * scale,
            cw - 240.0 * scale,
            TextStyle {
                role: FontRole::Mono,
                size_px: 22.0 * scale,
                line_height_px: 26.0 * scale,
                weight: 800,
                color: seal_col.with_opacity(op),
                align: None,
            },
            None,
        );

        if !self.spec.stamp.trim().is_empty() {
            let st_txt = self.spec.stamp.trim().to_uppercase();
            let st_style = TextStyle {
                role: FontRole::Condensed,
                size_px: 26.0 * scale,
                line_height_px: 30.0 * scale,
                weight: 800,
                color: seal_col.with_opacity(op),
                align: Some(Align::Center),
            };
            let sb = RenderSurface::measure_text(te, &st_txt, 240.0 * scale, st_style);
            let sw = sb.width + 28.0 * scale;
            let sx = cx + cw - sw - 48.0 * scale;
            let sy = cy + 28.0 * scale;
            let sc = seal_col.with_opacity(0.85 * op);
            surface.stroke_rect_borders(
                sx,
                sy,
                sw,
                38.0 * scale,
                Some((2.0, sc)),
                Some((2.0, sc)),
                Some((2.0, sc)),
                Some((2.0, sc)),
            );
            surface.draw_text(te, &st_txt, sx, sy + 5.0 * scale, sw, st_style, None);
        }

        surface.fill_rect(
            cx + 48.0 * scale,
            cy + 80.0 * scale,
            cw - 96.0 * scale,
            2.0 * scale,
            seal_col.with_opacity(0.55 * op),
        );

        let body_w = cw - 104.0 * scale;
        let body_sz = 35.0 * scale;
        let body_st = TextStyle {
            role: FontRole::Sans,
            size_px: body_sz,
            line_height_px: body_sz * 1.28,
            weight: 600,
            color: ink_main.with_opacity(0.92 * op),
            align: None,
        };
        let hl_st = TextStyle {
            weight: 800,
            color: ink_main.with_opacity(op),
            ..body_st
        };

        let mut ty = cy + 114.0 * scale;
        if !self.spec.line1.trim().is_empty() {
            let b1 = surface.draw_text(te, &self.spec.line1, cx + 52.0 * scale, ty, body_w, body_st, None);
            ty += b1.height + 18.0 * scale;
        }
        if !self.spec.highlight_line.trim().is_empty() {
            let hb = RenderSurface::measure_text(te, &self.spec.highlight_line, body_w, hl_st);
            if p_hl > 0.01 {
                let wipe_w = ((hb.width + 22.0 * scale).min(body_w + 16.0 * scale)) * p_hl;
                let marker_col = if dark_paper {
                    Rgba::new(216, 162, 58, (96.0 * op) as u8)
                } else {
                    Rgba::new(255, 222, 48, (212.0 * op) as u8)
                };
                surface.fill_rounded_rect(
                    cx + 44.0 * scale,
                    ty - 4.0 * scale,
                    wipe_w,
                    hb.height + 10.0 * scale,
                    3.0 * scale,
                    marker_col,
                );
            }
            let b2 = surface.draw_text(
                te,
                &self.spec.highlight_line,
                cx + 52.0 * scale,
                ty,
                body_w,
                hl_st,
                None,
            );
            ty += b2.height + 18.0 * scale;
        }
        if !self.spec.line3.trim().is_empty() {
            surface.draw_text(te, &self.spec.line3, cx + 52.0 * scale, ty, body_w, body_st, None);
        }
    }
}

// ---------------------------------------------------------------------------
// Public CLI Runners (`overlay-still`, `overlay-render`, `overlay-raw`)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct OverlayRenderResult {
    pub ok: bool,
    pub output_path: String,
    pub mode: String,
    pub width: u32,
    pub height: u32,
    pub frames_rendered: u32,
    pub elapsed_ms: f64,
    pub effective_fps: f64,
}

pub fn render_overlay_still_png(
    raw_spec: &Value,
    timestamp_sec: f64,
    width: u32,
    height: u32,
    out_png: &Path,
    fonts_dir: Option<&Path>,
) -> Result<OverlayRenderResult, String> {
    let t0 = Instant::now();
    let ov = PreparedOverlay::build(raw_spec)?;
    let font_db = shared_font_db(fonts_dir, text_needs_cjk_fonts(&raw_spec.to_string()));
    let mut surf = RenderSurface::new(width, height);
    let mut te = TextEngine::new(&font_db);
    let rgba = ov.render_frame_rgba(&mut surf, &mut te, timestamp_sec.max(0.0), (timestamp_sec + 2.0).max(3.0), 0);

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
    Ok(OverlayRenderResult {
        ok: true,
        output_path: out_png.to_string_lossy().to_string(),
        mode: ov.mode,
        width,
        height,
        frames_rendered: 1,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (1000.0 / ms.max(0.1) * 100.0).round() / 100.0,
    })
}

#[allow(clippy::too_many_arguments)]
pub fn render_overlay_video_or_raw(
    raw_spec: &Value,
    duration_sec: f64,
    fps: u32,
    width: u32,
    height: u32,
    shutter_angle_deg: f64,
    shutter_samples: usize,
    out_webm_or_mp4: Option<&Path>,
    raw_stdout: bool,
    fonts_dir: Option<&Path>,
) -> Result<OverlayRenderResult, String> {
    let t0 = Instant::now();
    let w = width.max(64) & !1;
    let h = height.max(64) & !1;
    let fps_val = fps.max(1);
    let dur = duration_sec.max(0.4);
    let total_frames = if raw_stdout {
        ((dur * (fps_val as f64)).ceil() as u32 + 2).max(2)
    } else {
        (dur * (fps_val as f64)).round().max(12.0) as u32
    };

    let ov = Arc::new(PreparedOverlay::build(raw_spec)?);
    let font_db = shared_font_db(fonts_dir, text_needs_cjk_fonts(&raw_spec.to_string()));
    let samples = if shutter_angle_deg <= 1.0 {
        1
    } else {
        shutter_samples.clamp(1, 6)
    };
    let shutter_span = (shutter_angle_deg / 360.0).clamp(0.0, 1.0);

    let mut ff_child = if let Some(out_p) = out_webm_or_mp4 {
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
            args.extend(crate::pipeline::h264_mp4_encode_args(fps_val, "16", "17", false));
        }
        args.push(out_p.to_string_lossy().to_string());
        Some(
            Command::new("ffmpeg")
                .args(&args)
                .stdin(Stdio::piped())
                .stderr(Stdio::piped())
                .spawn()
                .map_err(|e| format!("Failed spawning ffmpeg for overlay-render: {e}"))?,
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
                crate::canvas::with_worker_ctx(&font_db, w, h, |surf, te| {
                    let base_t = (f_idx as f64) / (fps_val as f64);
                    let active_samples = if base_t >= 1.15 && base_t <= dur - 0.30 {
                        1
                    } else {
                        samples
                    };
                    if active_samples == 1 {
                        ov.render_frame_rgba(surf, te, base_t, dur, f_idx)
                    } else {
                        let mut subs = Vec::with_capacity(active_samples);
                        for s_i in 0..active_samples {
                            let frac = ((s_i as f64) + 0.5) / (active_samples as f64);
                            let sub_t = ((f_idx as f64) + frac * shutter_span) / (fps_val as f64);
                            subs.push(ov.render_frame_rgba(surf, te, sub_t, dur, f_idx));
                        }
                        blend_subframes_linear_light(&subs)
                    }
                })
            })
            .collect();

        for rgba in &frames {
            if let Some(ref mut child) = ff_child
                && let Some(ref mut stdin) = child.stdin {
                    let _ = stdin.write_all(rgba);
                }
            if let Some(ref mut out_l) = stdout_lock {
                out_l
                    .write_all(rgba)
                    .map_err(|e| format!("Broken overlay raw stdout pipe: {e}"))?;
            }
        }
        batch_start = batch_end;
    }

    if let Some(mut child) = ff_child {
        drop(child.stdin.take());
        let out = child.wait_with_output().map_err(|e| e.to_string())?;
        if !out.status.success() {
            return Err(format!(
                "FFmpeg overlay encode failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            ));
        }
    }
    if let Some(mut out_l) = stdout_lock {
        let _ = out_l.flush();
    }

    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    let eff_fps = (total_frames as f64) / (ms / 1000.0).max(1e-6);
    Ok(OverlayRenderResult {
        ok: true,
        output_path: out_webm_or_mp4
            .map(|p| p.to_string_lossy().to_string())
            .unwrap_or_else(|| "pipe:1".to_string()),
        mode: ov.mode.clone(),
        width: w,
        height: h,
        frames_rendered: total_frames,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (eff_fps * 100.0).round() / 100.0,
    })
}
