//! Broadcast Art-Direction Palettes (`editorial_print`, `tactile_doc_dark`,
//! `archival_dossier`, `transparent_overlay`) & Safe-Zone Layout Geometry.

use crate::math::Rgba;
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum ThemeKind {
    EditorialPrint,
    TactileDocDark,
    ArchivalDossier,
    TransparentOverlay,
}

#[derive(Clone, Copy, Debug)]
pub struct BroadcastPalette {
    pub kind: ThemeKind,
    pub is_dark: bool,
    pub is_transparent: bool,
    pub bg: Rgba,
    pub bg_subtle: Rgba,
    pub glow_center: Rgba,
    pub ink: Rgba,
    pub navy: Rgba,
    pub muted: Rgba,
    pub hairline: Rgba,
    pub cobalt: Rgba,
    pub ochre: Rgba,
    pub terracotta: Rgba,
    pub teal: Rgba,
    pub top_strip: Rgba,
    pub grain_opacity: f32,
    pub vignette_opacity: f32,
}

impl BroadcastPalette {
    pub fn from_name(name: Option<&str>) -> Self {
        let key = name.unwrap_or("").trim().to_ascii_lowercase();
        match key.as_str() {
            "tactile_doc_dark" | "dark" | "science_slate" => Self {
                kind: ThemeKind::TactileDocDark,
                is_dark: true,
                is_transparent: false,
                bg: Rgba::rgb(0x14, 0x14, 0x13),
                bg_subtle: Rgba::rgb(0x1E, 0x1D, 0x1B),
                glow_center: Rgba::new(44, 42, 37, 115),
                ink: Rgba::rgb(0xED, 0xE9, 0xDF),
                navy: Rgba::rgb(0x25, 0x24, 0x20),
                muted: Rgba::rgb(0x9A, 0x96, 0x8C),
                hairline: Rgba::rgb(0x33, 0x31, 0x2C),
                cobalt: Rgba::rgb(0x5B, 0x8D, 0xBE),
                ochre: Rgba::rgb(0xD8, 0xA2, 0x3A),
                terracotta: Rgba::rgb(0xC8, 0x4B, 0x31),
                teal: Rgba::rgb(0x3F, 0x91, 0x85),
                top_strip: Rgba::rgb(0xD8, 0xA2, 0x3A),
                grain_opacity: 0.045,
                vignette_opacity: 0.26,
            },
            "archival_dossier" | "dossier" => Self {
                kind: ThemeKind::ArchivalDossier,
                is_dark: false,
                is_transparent: false,
                bg: Rgba::rgb(0xEF, 0xEC, 0xE4),
                bg_subtle: Rgba::rgb(0xE4, 0xDF, 0xD3),
                glow_center: Rgba::new(255, 253, 248, 120),
                ink: Rgba::rgb(0x1E, 0x1D, 0x1B),
                navy: Rgba::rgb(0x1A, 0x2B, 0x3C),
                muted: Rgba::rgb(0x5A, 0x56, 0x4F),
                hairline: Rgba::rgb(0xC9, 0xC2, 0xB4),
                cobalt: Rgba::rgb(0x1D, 0x4E, 0x89),
                ochre: Rgba::rgb(0xB3, 0x7A, 0x16),
                terracotta: Rgba::rgb(0xB8, 0x3B, 0x2A),
                teal: Rgba::rgb(0x1B, 0x66, 0x5B),
                top_strip: Rgba::rgb(0x1A, 0x2B, 0x3C),
                grain_opacity: 0.045,
                vignette_opacity: 0.14,
            },
            "transparent_overlay" | "transparent" | "rgba_overlay" => Self {
                kind: ThemeKind::TransparentOverlay,
                is_dark: true,
                is_transparent: true,
                bg: Rgba::new(0x14, 0x14, 0x13, 0),
                bg_subtle: Rgba::new(0x14, 0x14, 0x13, 218),
                glow_center: Rgba::new(0, 0, 0, 0),
                ink: Rgba::rgb(0xED, 0xE9, 0xDF),
                navy: Rgba::new(0x1E, 0x1D, 0x1B, 228),
                muted: Rgba::rgb(0xB8, 0xB3, 0xA8),
                hairline: Rgba::new(0xED, 0xE9, 0xDF, 68),
                cobalt: Rgba::rgb(0x6D, 0x9F, 0xD0),
                ochre: Rgba::rgb(0xE0, 0xAA, 0x3E),
                terracotta: Rgba::rgb(0xC8, 0x4B, 0x31),
                teal: Rgba::rgb(0x47, 0xA3, 0x95),
                top_strip: Rgba::rgb(0xE0, 0xAA, 0x3E),
                grain_opacity: 0.0,
                vignette_opacity: 0.0,
            },
            _ => Self {
                kind: ThemeKind::EditorialPrint,
                is_dark: false,
                is_transparent: false,
                bg: Rgba::rgb(0xF7, 0xF5, 0xF0),
                bg_subtle: Rgba::rgb(0xEF, 0xEC, 0xE4),
                glow_center: Rgba::new(255, 255, 255, 140),
                ink: Rgba::rgb(0x18, 0x1A, 0x1C),
                navy: Rgba::rgb(0x16, 0x26, 0x3A),
                muted: Rgba::rgb(0x5B, 0x61, 0x6A),
                hairline: Rgba::rgb(0xD4, 0xCE, 0xC2),
                cobalt: Rgba::rgb(0x1D, 0x4E, 0x89),
                ochre: Rgba::rgb(0xB8, 0x74, 0x14),
                terracotta: Rgba::rgb(0xB8, 0x3B, 0x2E),
                teal: Rgba::rgb(0x1B, 0x66, 0x5B),
                top_strip: Rgba::rgb(0x16, 0x26, 0x3A),
                grain_opacity: 0.038,
                vignette_opacity: 0.12,
            },
        }
    }

    pub fn resolve_accent_raw(&self, name_or_hex: Option<&str>) -> Rgba {
        let raw = name_or_hex.unwrap_or("").trim();
        if raw.is_empty() {
            return self.terracotta;
        }
        match raw.to_ascii_lowercase().as_str() {
            "ochre" | "gold" | "amber" | "brass" => self.ochre,
            "terracotta" | "rust" | "red" => self.terracotta,
            "cobalt" | "blue" => self.cobalt,
            "teal" | "green" => self.teal,
            "navy" => {
                if self.is_dark {
                    self.ink
                } else {
                    self.navy
                }
            }
            _ => Rgba::from_hex(raw).unwrap_or(self.terracotta),
        }
    }

    pub fn resolve_accent(&self, name_or_hex: Option<&str>) -> Rgba {
        self.resolve_accent_raw(name_or_hex)
            .sanitize_neon_red(self.terracotta)
    }
}

#[derive(Clone, Copy, Debug)]
pub struct SafeLayout {
    pub is_vertical: bool,
    pub scale: f32,
    pub padding_top: f32,
    pub padding_bottom: f32,
    pub padding_x: f32,
    pub content_width: f32,
    pub content_height: f32,
}

impl SafeLayout {
    pub fn for_canvas(width: u32, height: u32) -> Self {
        let w = width.max(64) as f32;
        let h = height.max(64) as f32;
        let is_vertical = height > width;
        if is_vertical {
            let scale = (w / 1080.0).min(h / 1920.0);
            let padding_top = 148.0 * scale;
            let padding_bottom = 460.0 * scale;
            let padding_x = 68.0 * scale;
            Self {
                is_vertical: true,
                scale,
                padding_top,
                padding_bottom,
                padding_x,
                content_width: (w - 2.0 * padding_x).max(40.0),
                content_height: (h - padding_top - padding_bottom).max(40.0),
            }
        } else {
            let scale = (w / 1920.0).min(h / 1080.0);
            let padding_top = 96.0 * scale;
            let padding_bottom = 140.0 * scale;
            let padding_x = 120.0 * scale;
            Self {
                is_vertical: false,
                scale,
                padding_top,
                padding_bottom,
                padding_x,
                content_width: (w - 2.0 * padding_x).max(40.0),
                content_height: (h - padding_top - padding_bottom).max(40.0),
            }
        }
    }
}
