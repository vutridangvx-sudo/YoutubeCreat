//! Zero-Browser International Documentary Cartography Engine (`map_engine.rs`).
//!
//! Renders `ne_50m_countries.geojson` (242 countries, 26 localized `NAME_*` languages)
//! + `world_relief_mercator.jpg` directly in pure Rust (`tiny-skia` + `cosmic-text` + `rayon`):
//!   - Seamless Pacific / Anti-meridian `±180°` wrapping (trans-Pacific routes & views never split)
//!   - Built-in geopolitical blocs (`EU27`, `EUROZONE`, `DACH`, `G7`, `NATO`, `ASEAN`, `MERCOSUR`, `BRICS`, `VISEGRAD`, `NORDICS`)
//!   - True 2.5D planar perspective camera (`zoom`, `center`, `bearing`, `pitch 0°..48°`) + 180° Linear-Light Motion Blur
//!   - Screen-space AABB label collision avoidance with automatic leader lines
//!   - International standard by default (`target_market != "vi"` / `map_standard = "international"`),
//!     with backward-compatible Vietnam sovereignty guard when `target_market == "vi"`.

use crate::canvas::{
    FontRole, RenderSurface, TextEngine, TextStyle, shared_font_db, text_needs_cjk_fonts,
};
use crate::math::{Rgba, blend_subframes_linear_light};
use cosmic_text::Align;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{HashMap, HashSet};
use std::f64::consts::PI;
use std::fs::File;
use std::io::{BufWriter, Cursor, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, OnceLock};
use std::time::Instant;
use tiny_skia::{
    Color as SkColor, FillRule, LineCap, LineJoin, Paint, PathBuilder, Pixmap, Stroke, StrokeDash,
    Transform,
};
use zune_jpeg::JpegDecoder;

// ---------------------------------------------------------------------------
// World GIS Atlas Cache (Loaded & Projected Once in < 25 ms)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug)]
pub struct ProjectedRing {
    /// Normalized Web Mercator `(mx, my)` in `[0..1, 0..1]`.
    pub pts: Vec<(f32, f32)>,
    pub min_mx: f32,
    pub max_mx: f32,
    pub min_my: f32,
    pub max_my: f32,
}

#[derive(Clone, Debug)]
pub struct CountryFeature {
    pub iso_a3: String,
    pub adm0_a3: String,
    pub iso_a2: String,
    pub label_lon: f64,
    pub label_lat: f64,
    pub label_rank: i32,
    pub names: HashMap<String, String>,
    pub exterior_rings: Vec<ProjectedRing>,
}

pub struct ReliefTexture {
    pub width: usize,
    pub height: usize,
    /// Grayscale luma `[0..255]` centered around 128.
    pub luma: Vec<u8>,
}

pub struct WorldAtlas {
    pub countries: Vec<CountryFeature>,
    pub relief: Option<ReliefTexture>,
}

static SHARED_ATLAS: OnceLock<Arc<WorldAtlas>> = OnceLock::new();

pub fn resolve_default_maps_dir() -> PathBuf {
    if let Ok(env_dir) = std::env::var("STUDIO_MAPS_DIR") {
        let p = PathBuf::from(env_dir);
        if p.is_dir() {
            return p;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        for anc in exe.ancestors().take(5) {
            let cand = anc.join("assets").join("graphics").join("maps");
            if cand.is_dir() {
                return cand;
            }
        }
    }
    let cwd_cand = PathBuf::from("assets").join("graphics").join("maps");
    if cwd_cand.is_dir() {
        return cwd_cand;
    }
    PathBuf::from(r"D:\social-video-pipeline\assets\graphics\maps")
}

pub fn shared_world_atlas(custom_dir: Option<&Path>) -> Result<Arc<WorldAtlas>, String> {
    if let Some(dir) = custom_dir {
        return Ok(Arc::new(load_world_atlas(dir)?));
    }
    if let Some(existing) = SHARED_ATLAS.get() {
        return Ok(existing.clone());
    }
    let loaded = Arc::new(load_world_atlas(&resolve_default_maps_dir())?);
    let _ = SHARED_ATLAS.set(loaded.clone());
    Ok(loaded)
}

#[inline]
pub fn lon_lat_to_mercator_norm(lon_deg: f64, lat_deg: f64) -> (f64, f64) {
    let mx = (lon_deg + 180.0) / 360.0;
    let lat_clamped = lat_deg.clamp(-85.051_128_78, 85.051_128_78);
    let lat_rad = lat_clamped.to_radians();
    let my = (1.0 - (lat_rad.tan() + 1.0 / lat_rad.cos()).ln() / PI) * 0.5;
    (mx, my.clamp(0.0, 1.0))
}

fn parse_ring_coords(coords_arr: &[Value]) -> Option<ProjectedRing> {
    if coords_arr.len() < 3 {
        return None;
    }
    let mut pts = Vec::with_capacity(coords_arr.len());
    let mut min_mx = f32::INFINITY;
    let mut max_mx = f32::NEG_INFINITY;
    let mut min_my = f32::INFINITY;
    let mut max_my = f32::NEG_INFINITY;

    for pt in coords_arr {
        let arr = pt.as_array()?;
        if arr.len() < 2 {
            continue;
        }
        let lon = arr[0].as_f64()?;
        let lat = arr[1].as_f64()?;
        let (mx, my) = lon_lat_to_mercator_norm(lon, lat);
        let fx = mx as f32;
        let fy = my as f32;
        min_mx = min_mx.min(fx);
        max_mx = max_mx.max(fx);
        min_my = min_my.min(fy);
        max_my = max_my.max(fy);
        pts.push((fx, fy));
    }
    // Skip degenerate anti-meridian spanning artifacts (> 0.85 world width in a single ring)
    if pts.len() < 3 || (max_mx - min_mx) > 0.85 {
        return None;
    }
    Some(ProjectedRing {
        pts,
        min_mx,
        max_mx,
        min_my,
        max_my,
    })
}

fn load_relief_jpeg(path: &Path) -> Option<ReliefTexture> {
    let bytes = std::fs::read(path).ok()?;
    let mut decoder = JpegDecoder::new(Cursor::new(&bytes));
    let pixels = decoder.decode().ok()?;
    let info = decoder.info()?;
    let w = info.width as usize;
    let h = info.height as usize;
    if w == 0 || h == 0 {
        return None;
    }
    let channels = pixels.len() / (w * h);
    let mut luma = Vec::with_capacity(w * h);
    if channels >= 3 {
        for px in pixels.chunks_exact(channels) {
            let y = ((77 * (px[0] as u32) + 150 * (px[1] as u32) + 29 * (px[2] as u32)) >> 8) as u8;
            luma.push(y);
        }
    } else if channels == 1 {
        luma.extend_from_slice(&pixels[..w * h]);
    } else {
        return None;
    }
    Some(ReliefTexture {
        width: w,
        height: h,
        luma,
    })
}

fn load_world_atlas(maps_dir: &Path) -> Result<WorldAtlas, String> {
    let geojson_path = {
        let p50 = maps_dir.join("ne_50m_countries.geojson");
        if p50.is_file() {
            p50
        } else {
            PathBuf::from(r"D:\social-video-pipeline\src\doc_templates\world_110m.geojson")
        }
    };
    let text = std::fs::read_to_string(&geojson_path)
        .map_err(|e| format!("Failed reading GeoJSON {}: {e}", geojson_path.display()))?;
    let root: Value =
        serde_json::from_str(&text).map_err(|e| format!("Invalid GeoJSON {}: {e}", geojson_path.display()))?;

    let feats = root
        .get("features")
        .and_then(|f| f.as_array())
        .ok_or_else(|| "GeoJSON missing `features` array".to_string())?;

    let lang_keys = [
        ("en", "NAME_EN"),
        ("ja", "NAME_JA"),
        ("pl", "NAME_PL"),
        ("de", "NAME_DE"),
        ("ko", "NAME_KO"),
        ("es", "NAME_ES"),
        ("fr", "NAME_FR"),
        ("id", "NAME_ID"),
        ("pt", "NAME_PT"),
        ("vi", "NAME_VI"),
        ("zh", "NAME_ZH"),
    ];

    let mut countries = Vec::with_capacity(feats.len());
    for feat in feats {
        let props = feat.get("properties").unwrap_or(&Value::Null);
        let geom = feat.get("geometry").unwrap_or(&Value::Null);
        let gtype = geom.get("type").and_then(|t| t.as_str()).unwrap_or("");
        let coords = geom.get("coordinates").and_then(|c| c.as_array());
        let Some(coords_arr) = coords else {
            continue;
        };

        let mut rings = Vec::new();
        if gtype == "Polygon" {
            if let Some(outer) = coords_arr.first().and_then(|r| r.as_array()) {
                if let Some(pr) = parse_ring_coords(outer) {
                    rings.push(pr);
                }
            }
        } else if gtype == "MultiPolygon" {
            for poly in coords_arr {
                if let Some(outer) = poly.as_array().and_then(|p| p.first()).and_then(|r| r.as_array()) {
                    if let Some(pr) = parse_ring_coords(outer) {
                        rings.push(pr);
                    }
                }
            }
        }
        if rings.is_empty() {
            continue;
        }

        let str_prop = |k: &str| -> String {
            props
                .get(k)
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_string()
        };
        let mut iso3 = str_prop("ISO_A3");
        if iso3.is_empty() || iso3 == "-99" {
            iso3 = str_prop("ISO_A3_EH");
        }
        if iso3.is_empty() || iso3 == "-99" {
            iso3 = str_prop("ADM0_A3");
        }
        let adm0 = str_prop("ADM0_A3");
        let iso2 = str_prop("ISO_A2");
        let base_name = {
            let n = str_prop("NAME_EN");
            if n.is_empty() { str_prop("NAME") } else { n }
        };

        let mut names = HashMap::new();
        names.insert("default".to_string(), base_name.clone());
        for (lang, key) in lang_keys {
            let val = str_prop(key);
            if !val.is_empty() {
                names.insert(lang.to_string(), val);
            }
        }

        // Compute fallback centroid from largest ring if LABEL_X / LABEL_Y missing
        let label_lon = props.get("LABEL_X").and_then(|v| v.as_f64()).unwrap_or_else(|| {
            let r = &rings[0];
            ((0.5 * (r.min_mx + r.max_mx)) as f64) * 360.0 - 180.0
        });
        let label_lat = props.get("LABEL_Y").and_then(|v| v.as_f64()).unwrap_or(20.0);
        let label_rank = props.get("LABELRANK").and_then(|v| v.as_i64()).unwrap_or(5) as i32;

        countries.push(CountryFeature {
            iso_a3: iso3.to_ascii_uppercase(),
            adm0_a3: adm0.to_ascii_uppercase(),
            iso_a2: iso2.to_ascii_uppercase(),
            label_lon,
            label_lat,
            label_rank,
            names,
            exterior_rings: rings,
        });
    }

    let relief = load_relief_jpeg(&maps_dir.join("world_relief_mercator.jpg"));
    Ok(WorldAtlas { countries, relief })
}

impl CountryFeature {
    pub fn localized_name(&self, lang: &str) -> &str {
        self.names
            .get(lang)
            .or_else(|| self.names.get("en"))
            .or_else(|| self.names.get("default"))
            .map(|s| s.as_str())
            .unwrap_or(&self.iso_a3)
    }

    pub fn matches_code(&self, raw_code: &str) -> bool {
        let code = raw_code.trim().to_ascii_uppercase();
        if code.is_empty() {
            return false;
        }
        self.iso_a3 == code
            || self.adm0_a3 == code
            || self.iso_a2 == code
            || self
                .names
                .values()
                .any(|n| n.eq_ignore_ascii_case(&code))
    }
}

// ---------------------------------------------------------------------------
// International Geopolitical Blocs Expansion
// ---------------------------------------------------------------------------

pub fn expand_geopolitical_bloc(code: &str) -> Option<(&'static [&'static str], (f64, f64))> {
    match code.trim().to_ascii_uppercase().as_str() {
        "EU27" | "EU" => Some((
            &[
                "AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA", "DEU", "GRC",
                "HUN", "IRL", "ITA", "LVA", "LTU", "LUX", "MLT", "NLD", "POL", "PRT", "ROU", "SVK",
                "SVN", "ESP", "SWE",
            ],
            (11.5, 49.5),
        )),
        "EUROZONE" => Some((
            &[
                "AUT", "BEL", "HRV", "CYP", "EST", "FIN", "FRA", "DEU", "GRC", "IRL", "ITA", "LVA",
                "LTU", "LUX", "MLT", "NLD", "PRT", "SVK", "SVN", "ESP",
            ],
            (8.5, 48.5),
        )),
        "DACH" => Some((&["DEU", "AUT", "CHE"], (10.4, 49.2))),
        "VISEGRAD" | "V4" => Some((&["POL", "CZE", "SVK", "HUN"], (19.2, 49.8))),
        "NORDICS" => Some((&["NOR", "SWE", "FIN", "DNK", "ISL"], (15.5, 62.0))),
        "G7" => Some((&["USA", "CAN", "GBR", "FRA", "DEU", "ITA", "JPN"], (2.0, 48.0))),
        "NATO" => Some((
            &[
                "USA", "CAN", "GBR", "FRA", "DEU", "ITA", "ESP", "PRT", "BEL", "NLD", "LUX", "DNK",
                "NOR", "ISL", "POL", "CZE", "HUN", "SVK", "SVN", "HRV", "ALB", "MNE", "MKD", "BGR",
                "ROU", "GRC", "TUR", "EST", "LVA", "LTU", "FIN", "SWE",
            ],
            (-25.0, 50.0),
        )),
        "ASEAN" => Some((
            &["BRN", "KHM", "IDN", "LAO", "MYS", "MMR", "PHL", "SGP", "THA", "VNM"],
            (106.0, 8.0),
        )),
        "MERCOSUR" => Some((&["ARG", "BRA", "PRY", "URY", "BOL"], (-56.0, -22.0))),
        "BRICS" => Some((&["BRA", "RUS", "IND", "CHN", "ZAF", "EGY", "ETH", "IRN", "ARE"], (65.0, 24.0))),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// 2.5D Documentary Camera & Pacific-Wrapped Projection
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, Debug)]
pub struct MapCamera {
    pub center_mx: f64,
    pub center_my: f64,
    pub world_px: f64,
    pub cos_b: f64,
    pub sin_b: f64,
    pub cos_p: f64,
    pub sin_p: f64,
    pub fov_d: f64,
    pub half_w: f64,
    pub half_h: f64,
    pub zoom: f64,
}

impl MapCamera {
    pub fn new(
        center_lon: f64,
        center_lat: f64,
        zoom: f64,
        pitch_deg: f64,
        bearing_deg: f64,
        width: u32,
        height: u32,
    ) -> Self {
        let (center_mx, center_my) = lon_lat_to_mercator_norm(center_lon, center_lat);
        let scale_ref = (width.max(height) as f64) / 1920.0;
        let world_px = 512.0 * 2.0_f64.powf(zoom.clamp(0.5, 13.0)) * scale_ref.max(0.35);
        let b_rad = (-bearing_deg).to_radians();
        let p_rad = pitch_deg.clamp(0.0, 48.0).to_radians();
        Self {
            center_mx,
            center_my,
            world_px,
            cos_b: b_rad.cos(),
            sin_b: b_rad.sin(),
            cos_p: p_rad.cos(),
            sin_p: p_rad.sin(),
            fov_d: 1.45 * (height.max(240) as f64),
            half_w: 0.5 * (width as f64),
            half_h: 0.5 * (height as f64),
            zoom,
        }
    }

    #[inline]
    pub fn project_mercator(&self, mx_wrapped: f64, my: f64) -> (f32, f32) {
        let dx = (mx_wrapped - self.center_mx) * self.world_px;
        let dy = (my - self.center_my) * self.world_px;
        let rx = dx * self.cos_b - dy * self.sin_b;
        let ry = dx * self.sin_b + dy * self.cos_b;

        let y_tilt = ry * self.cos_p;
        let z_depth = -ry * self.sin_p;
        let persp = self.fov_d / (self.fov_d + z_depth).max(0.22 * self.fov_d);

        let sx = self.half_w + rx * persp;
        let sy = self.half_h + y_tilt * persp;
        (sx as f32, sy as f32)
    }

    /// Projects `(lon, lat)` choosing the nearest Pacific/Atlantic periodic wrap `[-1, 0, +1]` to camera center.
    #[inline]
    pub fn project_lon_lat_nearest(&self, lon: f64, lat: f64) -> (f32, f32) {
        let (mut mx, my) = lon_lat_to_mercator_norm(lon, lat);
        let diff = mx - self.center_mx;
        if diff > 0.5 {
            mx -= 1.0;
        } else if diff < -0.5 {
            mx += 1.0;
        }
        self.project_mercator(mx, my)
    }

    /// Inverse screen `(sx, sy)` -> normalized Web Mercator `(mx in 0..1, my)` for relief texture sampling.
    #[inline]
    pub fn unproject_screen(&self, sx: f64, sy: f64) -> Option<(f64, f64)> {
        let ux = sx - self.half_w;
        let uy = sy - self.half_h;
        // Solve `uy = ry * cos_p * fov_d / (fov_d - ry * sin_p)` -> `ry * (uy * sin_p + fov_d * cos_p) = uy * fov_d`
        let denom = self.fov_d * self.cos_p - uy * self.sin_p;
        if denom.abs() < 1e-5 {
            return None;
        }
        let ry = (uy * self.fov_d) / denom;
        let z_depth = -ry * self.sin_p;
        let persp = self.fov_d / (self.fov_d + z_depth).max(0.22 * self.fov_d);
        let rx = ux / persp;

        // Inverse rotation
        let dx = rx * self.cos_b + ry * self.sin_b;
        let dy = -rx * self.sin_b + ry * self.cos_b;

        let mx = (self.center_mx + dx / self.world_px).rem_euclid(1.0);
        let my = self.center_my + dy / self.world_px;
        if !(0.0..=1.0).contains(&my) {
            return None;
        }
        Some((mx, my))
    }
}

// ---------------------------------------------------------------------------
// JSON Spec Schema (100% compatible with `map_animator.py` specs)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Deserialize)]
pub struct MapHighlightSpec {
    #[serde(default)]
    pub iso_a3: String,
    #[serde(default)]
    pub iso: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub color: String,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub stat: String,
    #[serde(default)]
    pub label_pos: Option<[f64; 2]>,
    #[serde(default = "default_true")]
    pub show_label: bool,
    #[serde(default)]
    pub appear_at: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct MapMarkerSpec {
    pub lon: f64,
    pub lat: f64,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub stat: String,
    #[serde(default)]
    pub color: String,
    #[serde(default)]
    pub appear_at: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct MapRouteSpec {
    pub from: [f64; 2],
    pub to: [f64; 2],
    #[serde(default)]
    pub color: String,
    #[serde(default)]
    pub label: String,
    #[serde(default = "default_dashed")]
    pub style: String,
    #[serde(default = "default_arch")]
    pub arch: f64,
    #[serde(default = "default_true")]
    pub arrow: bool,
    #[serde(default)]
    pub appear_at: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct LegendItemSpec {
    pub label: String,
    #[serde(default)]
    pub color: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct MapZoomSpec {
    #[serde(default)]
    pub theme: String,
    #[serde(default)]
    pub center: Option<[f64; 2]>,
    #[serde(default)]
    pub center_start: Option<[f64; 2]>,
    #[serde(default)]
    pub center_end: Option<[f64; 2]>,
    #[serde(default)]
    pub zoom_start: Option<f64>,
    #[serde(default)]
    pub zoom_end: Option<f64>,
    #[serde(default)]
    pub pitch_start: Option<f64>,
    #[serde(default)]
    pub pitch_end: Option<f64>,
    #[serde(default)]
    pub bearing_start: Option<f64>,
    #[serde(default)]
    pub bearing_end: Option<f64>,
    #[serde(default)]
    pub anim_duration_sec: Option<f64>,
    #[serde(default)]
    pub highlights: Vec<MapHighlightSpec>,
    #[serde(default)]
    pub markers: Vec<MapMarkerSpec>,
    #[serde(default)]
    pub routes: Vec<MapRouteSpec>,
    #[serde(default)]
    pub kicker: String,
    #[serde(default)]
    pub kicker_style: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub date_badge: String,
    #[serde(default)]
    pub source: Option<String>,
    #[serde(default)]
    pub legend: String,
    #[serde(default)]
    pub legend_items: Vec<LegendItemSpec>,
    #[serde(default)]
    pub map_standard: String,
    #[serde(default)]
    pub target_market: String,
    #[serde(default)]
    pub lang: String,
    #[serde(default)]
    pub show_vn_islands: Option<bool>,
}

fn default_true() -> bool {
    true
}
fn default_dashed() -> String {
    "dashed".to_string()
}
fn default_arch() -> f64 {
    0.18
}

#[derive(Clone, Debug)]
pub struct ResolvedCountryStyle {
    pub color: Rgba,
    pub appear_at: f64,
}

#[derive(Clone, Debug)]
pub struct CalloutPin {
    pub lon: f64,
    pub lat: f64,
    pub label: String,
    pub stat: String,
    pub color: Rgba,
    pub appear_at: f64,
    pub has_radar: bool,
    pub phase: f64,
}

pub struct PreparedMapScene {
    pub spec: MapZoomSpec,
    pub is_dark: bool,
    pub lang: String,
    pub show_vn_islands: bool,
    pub ocean_col: Rgba,
    pub land_col: Rgba,
    pub border_col: Rgba,
    pub hi_border_col: Rgba,
    pub grid_col: Rgba,
    pub neighbor_col: Rgba,
    pub badge_bg: Rgba,
    pub badge_fg: Rgba,
    pub accent: Rgba,
    pub relief_strength: f32,
    pub center_start: (f64, f64),
    pub center_end: (f64, f64),
    pub zoom_start: f64,
    pub zoom_end: f64,
    pub pitch_start: f64,
    pub pitch_end: f64,
    pub bearing_start: f64,
    pub bearing_end: f64,
    /// Map from `atlas.countries` index -> highlight style
    pub highlighted_indices: HashMap<usize, ResolvedCountryStyle>,
    pub callouts: Vec<CalloutPin>,
}

#[inline]
fn ease_in_out_cubic(t: f64) -> f64 {
    let x = t.clamp(0.0, 1.0);
    if x < 0.5 {
        4.0 * x * x * x
    } else {
        1.0 - (-2.0 * x + 2.0).powi(3) * 0.5
    }
}

/// Shortest angular delta `to - from` in `[-180, +180]` for seamless Pacific / Date-Line camera & routes.
#[inline]
pub fn shortest_lon_delta(from_lon: f64, to_lon: f64) -> f64 {
    ((to_lon - from_lon + 540.0).rem_euclid(360.0)) - 180.0
}

impl PreparedMapScene {
    pub fn build(raw_spec: &Value, atlas: &WorldAtlas) -> Result<Self, String> {
        let spec: MapZoomSpec =
            serde_json::from_value(raw_spec.clone()).map_err(|e| format!("Invalid MapZoomSpec: {e}"))?;

        let map_std = spec.map_standard.trim().to_ascii_lowercase();
        let raw_mkt = if !spec.target_market.trim().is_empty() {
            spec.target_market.trim()
        } else {
            spec.lang.trim()
        };
        let mkt = raw_mkt
            .to_ascii_lowercase()
            .split(['-', '_'])
            .next()
            .unwrap_or("")
            .to_string();

        let is_foreign = matches!(
            map_std.as_str(),
            "international" | "target_market" | "global" | "foreign"
        ) || (!mkt.is_empty() && mkt != "vi");

        let (show_vn_islands, lang) = if is_foreign {
            (spec.show_vn_islands.unwrap_or(false), if mkt.is_empty() { "en".to_string() } else { mkt })
        } else {
            if spec.show_vn_islands == Some(false) {
                return Err(
                    "Không được phép tắt hiển thị Quần đảo Hoàng Sa & Trường Sa (show_vn_islands=False bị cấm trên kênh thị trường vi)."
                        .to_string(),
                );
            }
            (true, "vi".to_string())
        };

        let theme_key = spec.theme.trim().to_ascii_lowercase();
        let is_dark = matches!(
            theme_key.as_str(),
            "dark_tactical" | "tactile_doc_dark" | "dark_editorial" | "dark" | "science_slate"
        );

        let (ocean_col, land_col, border_col, hi_border_col, grid_col, neighbor_col, relief_strength) =
            if is_dark {
                (
                    Rgba::rgb(0x12, 0x15, 0x1A),
                    Rgba::rgb(0x21, 0x26, 0x2E),
                    Rgba::rgb(0x39, 0x41, 0x4E),
                    Rgba::rgb(0xCB, 0xD5, 0xE1),
                    Rgba::new(148, 163, 184, 20),
                    Rgba::new(175, 183, 196, 118),
                    0.16_f32,
                )
            } else {
                (
                    Rgba::rgb(0xCF, 0xD6, 0xDC),
                    Rgba::rgb(0xEA, 0xE7, 0xE0),
                    Rgba::rgb(0xAB, 0xA6, 0x9C),
                    Rgba::rgb(0xF6, 0xF4, 0xEF),
                    Rgba::new(70, 66, 58, 20),
                    Rgba::new(72, 68, 60, 128),
                    0.18_f32,
                )
            };

        let badge_bg = Rgba::new(18, 21, 26, 234);
        let badge_fg = Rgba::rgb(0xF2, 0xF0, 0xEC);
        let accent = Rgba::rgb(0xC8, 0x4B, 0x31);
        let default_hi_col = if is_dark {
            Rgba::rgb(0xD8, 0xA2, 0x3A)
        } else {
            Rgba::rgb(0x1D, 0x4E, 0x89)
        };

        let c_st = spec.center_start.or(spec.center).unwrap_or([15.0, 48.0]);
        let c_en = spec.center_end.unwrap_or(c_st);
        let z_st = spec.zoom_start.unwrap_or(3.2);
        let z_en = spec.zoom_end.unwrap_or(z_st + 1.1);
        let p_st = spec.pitch_start.unwrap_or(0.0);
        let p_en = spec.pitch_end.unwrap_or(p_st);
        let b_st = spec.bearing_start.unwrap_or(0.0);
        let b_en = spec.bearing_end.unwrap_or(b_st);

        let mut highlighted_indices: HashMap<usize, ResolvedCountryStyle> = HashMap::new();
        let mut callouts: Vec<CalloutPin> = Vec::new();

        for h in &spec.highlights {
            let raw_code = if !h.iso_a3.trim().is_empty() {
                h.iso_a3.trim()
            } else if !h.iso.trim().is_empty() {
                h.iso.trim()
            } else {
                h.name.trim()
            };
            let col = Rgba::from_hex(&h.color)
                .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)))
                .unwrap_or(default_hi_col);

            if let Some((members, bloc_pos)) = expand_geopolitical_bloc(raw_code) {
                for &m_iso in members {
                    for (idx, cf) in atlas.countries.iter().enumerate() {
                        if cf.matches_code(m_iso) {
                            highlighted_indices.insert(
                                idx,
                                ResolvedCountryStyle {
                                    color: col,
                                    appear_at: h.appear_at,
                                },
                            );
                        }
                    }
                }
                if h.show_label && !h.label.trim().is_empty() {
                    let pos = h.label_pos.unwrap_or([bloc_pos.0, bloc_pos.1]);
                    callouts.push(CalloutPin {
                        lon: pos[0],
                        lat: pos[1],
                        label: h.label.trim().to_string(),
                        stat: h.stat.trim().to_string(),
                        color: col,
                        appear_at: h.appear_at,
                        has_radar: false,
                        phase: 0.0,
                    });
                }
            } else {
                let mut matched_country: Option<&CountryFeature> = None;
                for (idx, cf) in atlas.countries.iter().enumerate() {
                    if cf.matches_code(raw_code) {
                        highlighted_indices.insert(
                            idx,
                            ResolvedCountryStyle {
                                color: col,
                                appear_at: h.appear_at,
                            },
                        );
                        matched_country = Some(cf);
                    }
                }
                if h.show_label {
                    if let Some(cf) = matched_country {
                        let lbl = if !h.label.trim().is_empty() {
                            h.label.trim().to_string()
                        } else {
                            cf.localized_name(&lang).to_string()
                        };
                        let pos = h.label_pos.unwrap_or([cf.label_lon, cf.label_lat]);
                        let dup_marker = spec.markers.iter().any(|m| {
                            (!m.label.trim().is_empty() && m.label.trim().eq_ignore_ascii_case(&lbl))
                                || ((m.lon - pos[0]).hypot(m.lat - pos[1]) < 1.4)
                        });
                        if !dup_marker && !lbl.is_empty() {
                            callouts.push(CalloutPin {
                                lon: pos[0],
                                lat: pos[1],
                                label: lbl,
                                stat: h.stat.trim().to_string(),
                                color: col,
                                appear_at: h.appear_at,
                                has_radar: false,
                                phase: 0.0,
                            });
                        }
                    }
                }
            }
        }

        for (m_idx, mk) in spec.markers.iter().enumerate() {
            let col = Rgba::from_hex(&mk.color)
                .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)))
                .unwrap_or(accent);
            callouts.push(CalloutPin {
                lon: mk.lon,
                lat: mk.lat,
                label: mk.label.trim().to_string(),
                stat: mk.stat.trim().to_string(),
                color: col,
                appear_at: mk.appear_at,
                has_radar: true,
                phase: (m_idx as f64) * 0.45,
            });
        }

        Ok(Self {
            spec,
            is_dark,
            lang,
            show_vn_islands,
            ocean_col,
            land_col,
            border_col,
            hi_border_col,
            grid_col,
            neighbor_col,
            badge_bg,
            badge_fg,
            accent,
            relief_strength,
            center_start: (c_st[0], c_st[1]),
            center_end: (c_en[0], c_en[1]),
            zoom_start: z_st,
            zoom_end: z_en,
            pitch_start: p_st,
            pitch_end: p_en,
            bearing_start: b_st,
            bearing_end: b_en,
            highlighted_indices,
            callouts,
        })
    }

    pub fn camera_at_progress(&self, prog: f64, width: u32, height: u32) -> MapCamera {
        let e = ease_in_out_cubic(prog);
        let dlon = shortest_lon_delta(self.center_start.0, self.center_end.0);
        let lon = self.center_start.0 + dlon * e;
        let lat = self.center_start.1 + (self.center_end.1 - self.center_start.1) * e;
        let zoom = self.zoom_start + (self.zoom_end - self.zoom_start) * e;
        let pitch = self.pitch_start + (self.pitch_end - self.pitch_start) * e;
        let bearing = self.bearing_start + (self.bearing_end - self.bearing_start) * e;
        MapCamera::new(lon, lat, zoom, pitch, bearing, width, height)
    }

    /// Renders a single cartographic frame at normalized animation `prog in [0..1]` and `t_sec`.
    pub fn render_frame_rgba(
        &self,
        atlas: &WorldAtlas,
        surface: &mut RenderSurface,
        text_engine: &mut TextEngine,
        prog: f64,
        t_sec: f64,
        frame_seed: u32,
    ) -> Vec<u8> {
        let w = surface.width();
        let h = surface.height();
        let wf = w as f32;
        let hf = h as f32;
        let scale = (wf.max(hf) / 1920.0).max(0.45);
        let cam = self.camera_at_progress(prog, w, h);

        // 1. Ocean fill
        surface.clear(self.ocean_col);

        // 2. Graticule lat/lon grid (every 15 degrees)
        {
            let mut pb = PathBuilder::new();
            for lon_i in (-360..=360).step_by(15) {
                let lon = lon_i as f64;
                let (mx, _) = lon_lat_to_mercator_norm(lon, 0.0);
                if (mx - cam.center_mx).abs() > 1.15 {
                    continue;
                }
                let mut started = false;
                for lat_i in (-75..=75).step_by(15) {
                    let (_, my) = lon_lat_to_mercator_norm(0.0, lat_i as f64);
                    let (sx, sy) = cam.project_mercator(mx, my);
                    if !started {
                        pb.move_to(sx, sy);
                        started = true;
                    } else {
                        pb.line_to(sx, sy);
                    }
                }
            }
            for lat_i in (-75..=75).step_by(15) {
                let (_, my) = lon_lat_to_mercator_norm(0.0, lat_i as f64);
                let mut started = false;
                for step in -24..=24 {
                    let mx = cam.center_mx + (step as f64) * (15.0 / 360.0);
                    let (sx, sy) = cam.project_mercator(mx, my);
                    if !started {
                        pb.move_to(sx, sy);
                        started = true;
                    } else {
                        pb.line_to(sx, sy);
                    }
                }
            }
            if let Some(grid_path) = pb.finish() {
                let mut paint = Paint::default();
                paint.set_color(SkColor::from_rgba8(
                    self.grid_col.r,
                    self.grid_col.g,
                    self.grid_col.b,
                    self.grid_col.a,
                ));
                paint.anti_alias = true;
                let mut stroke = Stroke::default();
                stroke.width = (1.0 * scale).max(0.8);
                surface
                    .pixmap
                    .stroke_path(&grid_path, &paint, &stroke, Transform::identity(), None);
            }
        }

        // 3. Country polygons & borders across periodic wraps `[-1.0, 0.0, +1.0]`
        let view_span_mx = ((w.max(h) as f64) / cam.world_px) * 1.45;
        let vis_min_mx = (cam.center_mx - view_span_mx) as f32;
        let vis_max_mx = (cam.center_mx + view_span_mx) as f32;
        let vis_min_my = ((cam.center_my - view_span_mx) as f32).max(-0.1);
        let vis_max_my = ((cam.center_my + view_span_mx) as f32).min(1.1);

        let mut base_fill_pb = PathBuilder::new();
        let mut base_border_pb = PathBuilder::new();
        let mut hi_groups: Vec<(Rgba, PathBuilder)> = Vec::new();
        let mut hi_border_pb = PathBuilder::new();

        for wrap in [-1.0_f32, 0.0_f32, 1.0_f32] {
            for (c_idx, country) in atlas.countries.iter().enumerate() {
                let hi_active = self
                    .highlighted_indices
                    .get(&c_idx)
                    .filter(|st| st.appear_at <= prog + 0.001);

                for ring in &country.exterior_rings {
                    let r_min_x = ring.min_mx + wrap;
                    let r_max_x = ring.max_mx + wrap;
                    if r_max_x < vis_min_mx
                        || r_min_x > vis_max_mx
                        || ring.max_my < vis_min_my
                        || ring.min_my > vis_max_my
                    {
                        continue;
                    }

                    let append_ring = |pb: &mut PathBuilder| {
                        for (i, &(mx, my)) in ring.pts.iter().enumerate() {
                            let (sx, sy) = cam.project_mercator((mx + wrap) as f64, my as f64);
                            if i == 0 {
                                pb.move_to(sx, sy);
                            } else {
                                pb.line_to(sx, sy);
                            }
                        }
                        pb.close();
                    };

                    if let Some(st) = hi_active {
                        if let Some((_, group_pb)) = hi_groups.iter_mut().find(|(c, _)| *c == st.color) {
                            append_ring(group_pb);
                        } else {
                            let mut new_pb = PathBuilder::new();
                            append_ring(&mut new_pb);
                            hi_groups.push((st.color, new_pb));
                        }
                        append_ring(&mut hi_border_pb);
                    } else {
                        append_ring(&mut base_fill_pb);
                        append_ring(&mut base_border_pb);
                    }
                }
            }
        }

        if let Some(path) = base_fill_pb.finish() {
            let mut paint = Paint::default();
            paint.set_color(SkColor::from_rgba8(
                self.land_col.r,
                self.land_col.g,
                self.land_col.b,
                255,
            ));
            paint.anti_alias = true;
            surface
                .pixmap
                .fill_path(&path, &paint, FillRule::EvenOdd, Transform::identity(), None);
        }

        for (col, pb) in hi_groups {
            if let Some(path) = pb.finish() {
                let mut paint = Paint::default();
                paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, col.a));
                paint.anti_alias = true;
                surface
                    .pixmap
                    .fill_path(&path, &paint, FillRule::EvenOdd, Transform::identity(), None);
            }
        }

        // 4. Subtle Relief Texture Modulation over rendered terrain
        if let Some(ref relief) = atlas.relief {
            if self.relief_strength > 0.01 {
                self.apply_relief_modulation(&mut surface.pixmap, relief, &cam);
            }
        }

        // 5. Crisp Country Borders (base + highlighted)
        if let Some(path) = base_border_pb.finish() {
            let mut paint = Paint::default();
            paint.set_color(SkColor::from_rgba8(
                self.border_col.r,
                self.border_col.g,
                self.border_col.b,
                220,
            ));
            paint.anti_alias = true;
            let mut stroke = Stroke::default();
            stroke.width = (1.1 * scale).max(0.8);
            stroke.line_join = LineJoin::Round;
            surface
                .pixmap
                .stroke_path(&path, &paint, &stroke, Transform::identity(), None);
        }
        if let Some(path) = hi_border_pb.finish() {
            let mut paint = Paint::default();
            paint.set_color(SkColor::from_rgba8(
                self.hi_border_col.r,
                self.hi_border_col.g,
                self.hi_border_col.b,
                255,
            ));
            paint.anti_alias = true;
            let mut stroke = Stroke::default();
            stroke.width = (1.9 * scale).max(1.3);
            stroke.line_join = LineJoin::Round;
            surface
                .pixmap
                .stroke_path(&path, &paint, &stroke, Transform::identity(), None);
        }

        // 6. Subtle localized neighbor country names (when zoom >= 2.8, non-highlighted major states)
        let mut occupied_boxes: Vec<(f32, f32, f32, f32)> = Vec::new();
        // Reserve top-left title badge & bottom attribution zones from callout overlap
        occupied_boxes.push((0.0, 0.0, wf * 0.56, hf * 0.22));
        occupied_boxes.push((0.0, hf * 0.91, wf, hf));

        if cam.zoom >= 2.85 {
            let max_rank = if cam.zoom >= 4.5 { 4 } else { 2 };
            let nb_sz = (15.0 * scale).max(11.0);
            let nb_style = TextStyle {
                role: FontRole::Sans,
                size_px: nb_sz,
                line_height_px: nb_sz * 1.2,
                weight: 600,
                color: self.neighbor_col,
                align: Some(Align::Center),
            };
            let mut drawn_isos = HashSet::new();
            for (c_idx, cf) in atlas.countries.iter().enumerate() {
                if cf.label_rank > max_rank || self.highlighted_indices.contains_key(&c_idx) {
                    continue;
                }
                if !drawn_isos.insert(&cf.iso_a3) {
                    continue;
                }
                let (sx, sy) = cam.project_lon_lat_nearest(cf.label_lon, cf.label_lat);
                if sx < 80.0 * scale || sx > wf - 80.0 * scale || sy < 80.0 * scale || sy > hf - 80.0 * scale {
                    continue;
                }
                let name = cf.localized_name(&self.lang);
                let tb = RenderSurface::measure_text(text_engine, name, 220.0 * scale, nb_style);
                let bx = sx - tb.width * 0.5;
                let by = sy - tb.height * 0.5;
                if !box_overlaps(&occupied_boxes, bx - 8.0, by - 4.0, tb.width + 16.0, tb.height + 8.0) {
                    surface.draw_text(
                        text_engine,
                        name,
                        sx - 110.0 * scale,
                        by,
                        220.0 * scale,
                        nb_style,
                        None,
                    );
                    occupied_boxes.push((bx - 8.0, by - 4.0, tb.width + 16.0, tb.height + 8.0));
                }
            }
        }

        // 7. Progressive Geodesic / Arched Routes (with shortest-delta Pacific wrap + arrowheads)
        let mut route_mid_callouts: Vec<(f32, f32, String, Rgba)> = Vec::new();
        for rt in &self.spec.routes {
            let st_at = rt.appear_at.clamp(0.0, 0.99);
            let local_raw = ((prog - st_at) / (1.0 - st_at)).clamp(0.0, 1.0);
            if local_raw <= 0.01 {
                continue;
            }
            let re = ease_in_out_cubic(local_raw);
            let col = Rgba::from_hex(&rt.color)
                .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)))
                .unwrap_or(self.accent);
            let pts = sample_wrapped_route_screen(&cam, rt.from, rt.to, rt.arch, re, 48);
            if pts.len() >= 2 {
                let mut pb = PathBuilder::new();
                for (i, &(px, py)) in pts.iter().enumerate() {
                    if i == 0 {
                        pb.move_to(px, py);
                    } else {
                        pb.line_to(px, py);
                    }
                }
                if let Some(rpath) = pb.finish() {
                    let mut paint = Paint::default();
                    paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, 245));
                    paint.anti_alias = true;
                    let mut stroke = Stroke::default();
                    stroke.width = (3.4 * scale).max(2.0);
                    stroke.line_cap = LineCap::Round;
                    stroke.line_join = LineJoin::Round;
                    if !rt.style.trim().eq_ignore_ascii_case("solid") {
                        stroke.dash = StrokeDash::new(vec![10.0 * scale, 7.0 * scale], 0.0);
                    }
                    surface
                        .pixmap
                        .stroke_path(&rpath, &paint, &stroke, Transform::identity(), None);
                }

                // Directional arrowhead at live tip
                let tip = pts[pts.len() - 1];
                let prev = pts[pts.len() - 2];
                if rt.arrow {
                    let dx = tip.0 - prev.0;
                    let dy = tip.1 - prev.1;
                    let len = dx.hypot(dy).max(1e-3);
                    let ux = dx / len;
                    let uy = dy / len;
                    let ah = 13.0 * scale;
                    let aw = 6.8 * scale;
                    let bx = tip.0 - ux * ah;
                    let by = tip.1 - uy * ah;
                    let mut apb = PathBuilder::new();
                    apb.move_to(tip.0 + ux * 2.0 * scale, tip.1 + uy * 2.0 * scale);
                    apb.line_to(bx - uy * aw, by + ux * aw);
                    apb.line_to(bx + uy * aw, by - ux * aw);
                    apb.close();
                    if let Some(apath) = apb.finish() {
                        let mut paint = Paint::default();
                        paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, 255));
                        paint.anti_alias = true;
                        surface.pixmap.fill_path(
                            &apath,
                            &paint,
                            FillRule::Winding,
                            Transform::identity(),
                            None,
                        );
                    }
                }

                if !rt.label.trim().is_empty() && local_raw >= 0.48 {
                    let full_pts = sample_wrapped_route_screen(&cam, rt.from, rt.to, rt.arch, 1.0, 20);
                    let mid = full_pts[full_pts.len() / 2];
                    route_mid_callouts.push((mid.0, mid.1, rt.label.trim().to_string(), col));
                }
            }
        }

        // 8. Vietnam Sovereignty Markers (strictly enabled ONLY when `self.show_vn_islands` is true)
        if self.show_vn_islands {
            for (lon, lat, lbl) in [
                (112.95, 16.65, "QĐ. Hoàng Sa (VN)"),
                (115.15, 10.15, "QĐ. Trường Sa (VN)"),
            ] {
                let (sx, sy) = cam.project_lon_lat_nearest(lon, lat);
                if sx >= -20.0 && sx <= wf + 20.0 && sy >= -20.0 && sy <= hf + 20.0 {
                    surface.fill_rounded_rect(
                        sx - 3.5 * scale,
                        sy - 3.5 * scale,
                        7.0 * scale,
                        7.0 * scale,
                        3.5 * scale,
                        self.accent,
                    );
                    draw_decollided_badge(
                        surface,
                        text_engine,
                        &mut occupied_boxes,
                        sx,
                        sy,
                        lbl,
                        "",
                        self.accent,
                        self.badge_bg,
                        self.badge_fg,
                        13.5 * scale,
                        scale,
                    );
                }
            }
        }

        // 9. Country & Radar Pin Callouts with AABB Screen-Space De-collision
        for pin in &self.callouts {
            if prog + 0.001 < pin.appear_at {
                continue;
            }
            let (sx, sy) = cam.project_lon_lat_nearest(pin.lon, pin.lat);
            if sx < -40.0 || sx > wf + 40.0 || sy < -40.0 || sy > hf + 40.0 {
                continue;
            }
            if pin.has_radar {
                let pulse = ((t_sec * 1.45 + pin.phase).fract()) as f32;
                let ring_r = (7.0 + 18.0 * pulse) * scale;
                let ring_alpha = ((1.0 - pulse) * 190.0).round() as u8;
                draw_circle_stroke(
                    &mut surface.pixmap,
                    sx,
                    sy,
                    ring_r,
                    1.8 * scale,
                    Rgba::new(pin.color.r, pin.color.g, pin.color.b, ring_alpha),
                );
                surface.fill_rounded_rect(
                    sx - 5.0 * scale,
                    sy - 5.0 * scale,
                    10.0 * scale,
                    10.0 * scale,
                    5.0 * scale,
                    pin.color,
                );
            }
            if !pin.label.is_empty() {
                draw_decollided_badge(
                    surface,
                    text_engine,
                    &mut occupied_boxes,
                    sx,
                    sy,
                    &pin.label,
                    &pin.stat,
                    pin.color,
                    self.badge_bg,
                    self.badge_fg,
                    18.5 * scale,
                    scale,
                );
            }
        }

        for (mx, my, rlbl, rcol) in route_mid_callouts {
            draw_decollided_badge(
                surface,
                text_engine,
                &mut occupied_boxes,
                mx,
                my,
                &rlbl,
                "",
                rcol,
                self.badge_bg,
                self.badge_fg,
                16.0 * scale,
                scale,
            );
        }

        // 10. Top-Left Editorial Title Plaque (`date_badge`, `kicker`, `title`)
        self.draw_editorial_header_overlay(surface, text_engine, scale);

        // 11. Legend & Localized Source Attribution
        self.draw_footer_and_legend(surface, text_engine, scale);

        // 12. Subtle Edge Vignette & Optical Grain
        let finish_palette = crate::theme::BroadcastPalette::from_name(Some(if self.is_dark {
            "tactile_doc_dark"
        } else {
            "editorial_print"
        }));
        surface.finalize_to_straight_rgba(&finish_palette, frame_seed)
    }

    fn apply_relief_modulation(&self, pixmap: &mut Pixmap, relief: &ReliefTexture, cam: &MapCamera) {
        let w = pixmap.width() as usize;
        let h = pixmap.height() as usize;
        let rw = relief.width;
        let rh = relief.height;
        let strength = self.relief_strength;
        let data = pixmap.data_mut();

        // Step 1x1 across canvas using fast inverse projection + bilinear relief filtering
        for y in 0..h {
            let sy = (y as f64) + 0.5;
            let row_off = y * w * 4;
            for x in 0..w {
                let Some((mx, my)) = cam.unproject_screen((x as f64) + 0.5, sy) else {
                    continue;
                };
                let fx_pos = (mx * (rw as f64) - 0.5).rem_euclid(rw as f64);
                let fy_pos = (my * (rh as f64) - 0.5).clamp(0.0, (rh.saturating_sub(1)) as f64);
                let x0 = (fx_pos.floor() as usize).min(rw - 1);
                let x1 = (x0 + 1) % rw;
                let y0 = (fy_pos.floor() as usize).min(rh - 1);
                let y1 = (y0 + 1).min(rh - 1);
                let wx = (fx_pos - (x0 as f64)) as f32;
                let wy = (fy_pos - (y0 as f64)) as f32;

                let top = (relief.luma[y0 * rw + x0] as f32) * (1.0 - wx)
                    + (relief.luma[y0 * rw + x1] as f32) * wx;
                let bot = (relief.luma[y1 * rw + x0] as f32) * (1.0 - wx)
                    + (relief.luma[y1 * rw + x1] as f32) * wx;
                let luma = top * (1.0 - wy) + bot * wy;
                let delta = ((luma - 128.0) * strength) as i32;
                if delta == 0 {
                    continue;
                }
                let idx = row_off + x * 4;
                data[idx] = (data[idx] as i32 + delta).clamp(0, 255) as u8;
                data[idx + 1] = (data[idx + 1] as i32 + delta).clamp(0, 255) as u8;
                data[idx + 2] = (data[idx + 2] as i32 + delta).clamp(0, 255) as u8;
            }
        }
    }

    fn draw_editorial_header_overlay(
        &self,
        surface: &mut RenderSurface,
        text_engine: &mut TextEngine,
        scale: f32,
    ) {
        let has_header = !self.spec.kicker.trim().is_empty()
            || !self.spec.title.trim().is_empty()
            || !self.spec.date_badge.trim().is_empty();
        if !has_header {
            return;
        }
        let wf = surface.width() as f32;
        let pad_x = 42.0 * scale;
        let pad_y = 36.0 * scale;
        let card_max_w = (wf * 0.52).clamp(320.0 * scale, 820.0 * scale);
        let inner_w = card_max_w - 36.0 * scale;

        let kicker_str = if !self.spec.date_badge.trim().is_empty() && !self.spec.kicker.trim().is_empty() {
            format!("{} · {}", self.spec.date_badge.trim(), self.spec.kicker.trim())
        } else if !self.spec.date_badge.trim().is_empty() {
            self.spec.date_badge.trim().to_string()
        } else {
            self.spec.kicker.trim().to_string()
        };

        let k_sz = 16.5 * scale;
        let t_sz = 31.0 * scale;
        let k_col = if self.spec.kicker_style.trim().eq_ignore_ascii_case("alert") {
            self.accent
        } else {
            Rgba::rgb(0xD8, 0xA2, 0x3A)
        };

        let k_st = TextStyle {
            role: FontRole::Mono,
            size_px: k_sz,
            line_height_px: k_sz * 1.25,
            weight: 700,
            color: k_col,
            align: None,
        };
        let t_st = TextStyle {
            role: FontRole::Sans,
            size_px: t_sz,
            line_height_px: t_sz * 1.18,
            weight: 800,
            color: self.badge_fg,
            align: None,
        };

        let kb = RenderSurface::measure_text(text_engine, &kicker_str, inner_w, k_st);
        let tb = RenderSurface::measure_text(text_engine, &self.spec.title, inner_w, t_st);
        let box_w = (kb.width.max(tb.width) + 42.0 * scale).clamp(220.0 * scale, card_max_w);
        let box_h = 28.0 * scale
            + kb.height
            + if tb.height > 0.0 { 8.0 * scale + tb.height } else { 0.0 };

        surface.fill_rounded_rect(pad_x, pad_y, box_w, box_h, 3.0 * scale, self.badge_bg);
        surface.fill_rect(pad_x, pad_y, (4.0 * scale).max(2.0), box_h, k_col);

        let mut cy = pad_y + 14.0 * scale;
        if kb.height > 0.0 {
            surface.draw_text(text_engine, &kicker_str, pad_x + 18.0 * scale, cy, inner_w, k_st, None);
            cy += kb.height + 8.0 * scale;
        }
        if tb.height > 0.0 {
            surface.draw_text(
                text_engine,
                &self.spec.title,
                pad_x + 18.0 * scale,
                cy,
                inner_w,
                t_st,
                None,
            );
        }
    }

    fn draw_footer_and_legend(
        &self,
        surface: &mut RenderSurface,
        text_engine: &mut TextEngine,
        scale: f32,
    ) {
        let wf = surface.width() as f32;
        let hf = surface.height() as f32;
        let raw_src = self
            .spec
            .source
            .as_deref()
            .unwrap_or("Natural Earth GIS (1:50m)")
            .trim();
        if !raw_src.is_empty() {
            let prefix = match self.lang.as_str() {
                "ja" => "地図データ: ",
                "de" => "Karte: ",
                "pl" | "es" | "pt" => "Mapa: ",
                "ko" => "지도 데이터: ",
                "vi" => "Bản đồ: ",
                _ => "Map: ",
            };
            let full_src = format!("{prefix}{raw_src}");
            let s_sz = 14.5 * scale;
            let s_col = if self.is_dark {
                Rgba::new(205, 210, 218, 175)
            } else {
                Rgba::new(45, 48, 54, 185)
            };
            surface.draw_text(
                text_engine,
                &full_src,
                42.0 * scale,
                hf - 36.0 * scale,
                wf * 0.55,
                TextStyle {
                    role: FontRole::Mono,
                    size_px: s_sz,
                    line_height_px: s_sz * 1.2,
                    weight: 600,
                    color: s_col,
                    align: None,
                },
                None,
            );
        }

        if !self.spec.legend_items.is_empty() {
            let mut cur_x = wf - 42.0 * scale;
            let ly = hf - 44.0 * scale;
            let l_sz = 15.0 * scale;
            for item in self.spec.legend_items.iter().rev() {
                let col = Rgba::from_hex(&item.color)
                    .map(|c| c.sanitize_neon_red(Rgba::rgb(0xC8, 0x4B, 0x31)))
                    .unwrap_or(self.accent);
                let l_st = TextStyle {
                    role: FontRole::Mono,
                    size_px: l_sz,
                    line_height_px: l_sz * 1.2,
                    weight: 700,
                    color: self.badge_fg,
                    align: None,
                };
                let tb = RenderSurface::measure_text(text_engine, &item.label, 320.0 * scale, l_st);
                let chip_w = tb.width + 38.0 * scale;
                let chip_h = 30.0 * scale;
                cur_x -= chip_w;
                surface.fill_rounded_rect(cur_x, ly, chip_w, chip_h, 3.0 * scale, self.badge_bg);
                surface.fill_rect(
                    cur_x + 10.0 * scale,
                    ly + 9.0 * scale,
                    12.0 * scale,
                    12.0 * scale,
                    col,
                );
                surface.draw_text(
                    text_engine,
                    &item.label,
                    cur_x + 28.0 * scale,
                    ly + 6.0 * scale,
                    320.0 * scale,
                    l_st,
                    None,
                );
                cur_x -= 10.0 * scale;
            }
        }
    }
}

fn box_overlaps(existing: &[(f32, f32, f32, f32)], x: f32, y: f32, w: f32, h: f32) -> bool {
    for &(ex, ey, ew, eh) in existing {
        if x < ex + ew && x + w > ex && y < ey + eh && y + h > ey {
            return true;
        }
    }
    false
}

#[allow(clippy::too_many_arguments)]
fn draw_decollided_badge(
    surface: &mut RenderSurface,
    text_engine: &mut TextEngine,
    occupied: &mut Vec<(f32, f32, f32, f32)>,
    anchor_x: f32,
    anchor_y: f32,
    label: &str,
    stat: &str,
    accent: Rgba,
    bg: Rgba,
    fg: Rgba,
    font_sz: f32,
    scale: f32,
) {
    let wf = surface.width() as f32;
    let hf = surface.height() as f32;
    let lbl_st = TextStyle {
        role: FontRole::Sans,
        size_px: font_sz,
        line_height_px: font_sz * 1.2,
        weight: 800,
        color: fg,
        align: None,
    };
    let stat_st = TextStyle {
        role: FontRole::Mono,
        size_px: font_sz * 0.88,
        line_height_px: font_sz * 1.15,
        weight: 700,
        color: Rgba::rgb(0xE8, 0xC5, 0x47),
        align: None,
    };
    let max_bw = 360.0 * scale;
    let lb = RenderSurface::measure_text(text_engine, label, max_bw, lbl_st);
    let sb = if !stat.is_empty() {
        RenderSurface::measure_text(text_engine, stat, max_bw, stat_st)
    } else {
        Default::default()
    };

    let pad_x = 12.0 * scale;
    let pad_y = 7.0 * scale;
    let bw = lb.width
        + (if sb.width > 0.0 { 10.0 * scale + sb.width } else { 0.0 })
        + pad_x * 2.0
        + 4.0 * scale;
    let bh = lb.height.max(sb.height) + pad_y * 2.0;

    let offsets: [(f32, f32); 8] = [
        (12.0 * scale, -bh * 0.5),
        (12.0 * scale, -bh - 10.0 * scale),
        (12.0 * scale, 10.0 * scale),
        (-bw - 12.0 * scale, -bh * 0.5),
        (-bw * 0.5, -bh - 16.0 * scale),
        (-bw * 0.5, 16.0 * scale),
        (18.0 * scale, -bh * 1.65),
        (-bw - 18.0 * scale, bh * 0.75),
    ];

    let mut chosen = (
        (anchor_x + offsets[0].0).clamp(16.0 * scale, (wf - bw - 16.0 * scale).max(16.0)),
        (anchor_y + offsets[0].1).clamp(16.0 * scale, (hf - bh - 16.0 * scale).max(16.0)),
    );
    let mut nudged = false;

    for (idx, &(ox, oy)) in offsets.iter().enumerate() {
        let cx = anchor_x + ox;
        let cy = anchor_y + oy;
        if cx < 14.0 * scale || cx + bw > wf - 14.0 * scale || cy < 14.0 * scale || cy + bh > hf - 14.0 * scale {
            continue;
        }
        if !box_overlaps(occupied, cx - 5.0 * scale, cy - 4.0 * scale, bw + 10.0 * scale, bh + 8.0 * scale) {
            chosen = (cx, cy);
            nudged = idx >= 4;
            break;
        }
    }

    occupied.push((
        chosen.0 - 5.0 * scale,
        chosen.1 - 4.0 * scale,
        bw + 10.0 * scale,
        bh + 8.0 * scale,
    ));

    if nudged {
        let mut pb = PathBuilder::new();
        pb.move_to(anchor_x, anchor_y);
        pb.line_to(chosen.0 + bw * 0.5, chosen.1 + bh * 0.5);
        if let Some(lp) = pb.finish() {
            let mut paint = Paint::default();
            paint.set_color(SkColor::from_rgba8(accent.r, accent.g, accent.b, 195));
            paint.anti_alias = true;
            let mut st = Stroke::default();
            st.width = (1.4 * scale).max(1.0);
            surface
                .pixmap
                .stroke_path(&lp, &paint, &st, Transform::identity(), None);
        }
    }

    surface.fill_rounded_rect(chosen.0, chosen.1, bw, bh, 3.0 * scale, bg);
    surface.fill_rect(chosen.0, chosen.1, (3.5 * scale).max(2.0), bh, accent);
    surface.draw_text(
        text_engine,
        label,
        chosen.0 + pad_x + 3.0 * scale,
        chosen.1 + pad_y,
        max_bw,
        lbl_st,
        None,
    );
    if sb.width > 0.0 {
        surface.draw_text(
            text_engine,
            stat,
            chosen.0 + pad_x + 3.0 * scale + lb.width + 10.0 * scale,
            chosen.1 + pad_y + 1.0 * scale,
            max_bw,
            stat_st,
            None,
        );
    }
}

fn draw_circle_stroke(pixmap: &mut Pixmap, cx: f32, cy: f32, r: f32, width: f32, col: Rgba) {
    if r <= 0.5 || col.a == 0 {
        return;
    }
    let k = 0.552_284_8 * r;
    let mut pb = PathBuilder::new();
    pb.move_to(cx, cy - r);
    pb.cubic_to(cx + k, cy - r, cx + r, cy - k, cx + r, cy);
    pb.cubic_to(cx + r, cy + k, cx + k, cy + r, cx, cy + r);
    pb.cubic_to(cx - k, cy + r, cx - r, cy + k, cx - r, cy);
    pb.cubic_to(cx - r, cy - k, cx - k, cy - r, cx, cy - r);
    pb.close();
    if let Some(p) = pb.finish() {
        let mut paint = Paint::default();
        paint.set_color(SkColor::from_rgba8(col.r, col.g, col.b, col.a));
        paint.anti_alias = true;
        let mut stroke = Stroke::default();
        stroke.width = width.max(1.0);
        pixmap.stroke_path(&p, &paint, &stroke, Transform::identity(), None);
    }
}

fn sample_wrapped_route_screen(
    cam: &MapCamera,
    from: [f64; 2],
    to: [f64; 2],
    arch: f64,
    progress: f64,
    steps: usize,
) -> Vec<(f32, f32)> {
    let dlon = shortest_lon_delta(from[0], to[0]);
    let dlat = to[1] - from[1];
    let dist = dlon.hypot(dlat).max(1e-4);
    // Perpendicular arch lift toward north/equator
    let perp_lon = -dlat / dist * dist * arch * 0.45;
    let perp_lat = (dlon.abs() / dist) * dist * arch.abs().max(0.12) * 0.65;

    let mid_lon = from[0] + 0.5 * dlon + perp_lon;
    let mid_lat = (from[1] + 0.5 * dlat + perp_lat).clamp(-82.0, 82.0);

    // Anchor start near camera wrap so the entire continuous curve stays on one side
    let (mut start_mx, _) = lon_lat_to_mercator_norm(from[0], from[1]);
    if start_mx - cam.center_mx > 0.5 {
        start_mx -= 1.0;
    } else if start_mx - cam.center_mx < -0.5 {
        start_mx += 1.0;
    }
    let base_lon_unwrapped = start_mx * 360.0 - 180.0;
    let end_lon_unwrapped = base_lon_unwrapped + dlon;
    let ctrl_lon_unwrapped = base_lon_unwrapped + (mid_lon - from[0]);

    let n = ((steps as f64) * progress.clamp(0.03, 1.0)).ceil().max(2.0) as usize;
    let mut out = Vec::with_capacity(n + 1);
    for i in 0..=n {
        let t = (i as f64 / (n as f64)) * progress.clamp(0.03, 1.0);
        let omt = 1.0 - t;
        let lon_t =
            omt * omt * base_lon_unwrapped + 2.0 * omt * t * ctrl_lon_unwrapped + t * t * end_lon_unwrapped;
        let lat_t = omt * omt * from[1] + 2.0 * omt * t * mid_lat + t * t * to[1];
        let mx = (lon_t + 180.0) / 360.0;
        let (_, my) = lon_lat_to_mercator_norm(0.0, lat_t);
        out.push(cam.project_mercator(mx, my));
    }
    out
}

// ---------------------------------------------------------------------------
// Public CLI Entrypoints (`map-still`, `map-render`, `map-raw`)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct MapRenderResult {
    pub ok: bool,
    pub output_path: String,
    pub width: u32,
    pub height: u32,
    pub frames_rendered: u32,
    pub elapsed_ms: f64,
    pub effective_fps: f64,
    pub lang: String,
    pub show_vn_islands: bool,
}

fn map_needs_cjk(raw_spec: &Value, lang: &str) -> bool {
    matches!(lang, "ja" | "ko" | "zh") || text_needs_cjk_fonts(&raw_spec.to_string())
}

pub fn render_map_still_png(
    raw_spec: &Value,
    progress: f64,
    width: u32,
    height: u32,
    out_png: &Path,
    maps_dir: Option<&Path>,
    fonts_dir: Option<&Path>,
) -> Result<MapRenderResult, String> {
    let t0 = Instant::now();
    let atlas = shared_world_atlas(maps_dir)?;
    let scene = PreparedMapScene::build(raw_spec, &atlas)?;
    let font_db = shared_font_db(fonts_dir, map_needs_cjk(raw_spec, &scene.lang));

    let mut surface = RenderSurface::new(width, height);
    let mut te = TextEngine::new(&font_db);
    let rgba = scene.render_frame_rgba(&atlas, &mut surface, &mut te, progress.clamp(0.0, 1.0), 1.4, 0);

    if let Some(parent) = out_png.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let file = File::create(out_png).map_err(|e| format!("Failed creating {}: {e}", out_png.display()))?;
    let mut enc = png::Encoder::new(BufWriter::new(file), width, height);
    enc.set_color(png::ColorType::Rgba);
    enc.set_depth(png::BitDepth::Eight);
    enc.set_compression(png::Compression::Fast);
    let mut w = enc.write_header().map_err(|e| e.to_string())?;
    w.write_image_data(&rgba).map_err(|e| e.to_string())?;

    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    Ok(MapRenderResult {
        ok: true,
        output_path: out_png.to_string_lossy().to_string(),
        width,
        height,
        frames_rendered: 1,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (1000.0 / ms.max(0.1) * 100.0).round() / 100.0,
        lang: scene.lang,
        show_vn_islands: scene.show_vn_islands,
    })
}

pub fn render_map_video_or_raw(
    raw_spec: &Value,
    duration_sec: f64,
    fps: u32,
    width: u32,
    height: u32,
    shutter_angle_deg: f64,
    shutter_samples: usize,
    out_mp4: Option<&Path>,
    raw_stdout: bool,
    maps_dir: Option<&Path>,
    fonts_dir: Option<&Path>,
) -> Result<MapRenderResult, String> {
    let t0 = Instant::now();
    let w = width.max(64) & !1;
    let h = height.max(64) & !1;
    let fps_val = fps.max(1);
    let dur = duration_sec.max(0.5);
    // Match `map_animator.py` frame count convention (`ceil(duration * fps) + 2` for raw stream, exact `round` for MP4)
    let total_frames = if raw_stdout {
        ((dur * (fps_val as f64)).ceil() as u32 + 2).max(2)
    } else {
        (dur * (fps_val as f64)).round().max(15.0) as u32
    };
    let anim_dur = self_anim_dur(raw_spec, dur);

    let atlas = shared_world_atlas(maps_dir)?;
    let scene = Arc::new(PreparedMapScene::build(raw_spec, &atlas)?);
    let font_db = shared_font_db(fonts_dir, map_needs_cjk(raw_spec, &scene.lang));

    let samples = if shutter_angle_deg <= 1.0 {
        1
    } else {
        shutter_samples.clamp(1, 8)
    };
    let shutter_span = (shutter_angle_deg / 360.0).clamp(0.0, 1.0);

    let mut ff_child = if let Some(mp4_path) = out_mp4 {
        if let Some(parent) = mp4_path.parent() {
            std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let child = Command::new("ffmpeg")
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
                &format!("{w}x{h}"),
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
                "-t",
                &format!("{dur:.3}"),
                &mp4_path.to_string_lossy(),
            ])
            .stdin(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("Failed spawning ffmpeg for map-render: {e}"))?;
        Some(child)
    } else {
        None
    };

    let mut stdout_handle = if raw_stdout {
        Some(std::io::stdout().lock())
    } else {
        None
    };

    let batch_size: u32 = 16;
    let mut batch_start = 0_u32;
    while batch_start < total_frames {
        let batch_end = (batch_start + batch_size).min(total_frames);
        let indices: Vec<u32> = (batch_start..batch_end).collect();

        let rendered: Vec<Vec<u8>> = indices
            .into_par_iter()
            .map(|f_idx| {
                let mut surf = RenderSurface::new(w, h);
                let mut te = TextEngine::new(&font_db);
                let base_t = (f_idx as f64) / (fps_val as f64);
                // Camera motion finishes at `anim_dur`; during static hold skip redundant sub-frame blur!
                let active_samples = if base_t >= anim_dur { 1 } else { samples };
                if active_samples == 1 {
                    let pr = (base_t / anim_dur).clamp(0.0, 1.0);
                    scene.render_frame_rgba(&atlas, &mut surf, &mut te, pr, base_t, f_idx)
                } else {
                    let mut subs = Vec::with_capacity(active_samples);
                    for s_i in 0..active_samples {
                        let frac = ((s_i as f64) + 0.5) / (active_samples as f64);
                        let sub_t = ((f_idx as f64) + frac * shutter_span) / (fps_val as f64);
                        let pr = (sub_t / anim_dur).clamp(0.0, 1.0);
                        subs.push(scene.render_frame_rgba(&atlas, &mut surf, &mut te, pr, sub_t, f_idx));
                    }
                    blend_subframes_linear_light(&subs)
                }
            })
            .collect();

        for rgba in &rendered {
            if let Some(ref mut child) = ff_child {
                if let Some(ref mut stdin) = child.stdin {
                    let _ = stdin.write_all(rgba);
                }
            }
            if let Some(ref mut out_lock) = stdout_handle {
                out_lock
                    .write_all(rgba)
                    .map_err(|e| format!("Broken raw map stdout pipe: {e}"))?;
            }
        }
        batch_start = batch_end;
    }

    if let Some(mut child) = ff_child {
        drop(child.stdin.take());
        let out = child.wait_with_output().map_err(|e| e.to_string())?;
        if !out.status.success() {
            return Err(format!(
                "FFmpeg map encode failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            ));
        }
    }
    if let Some(mut out_lock) = stdout_handle {
        let _ = out_lock.flush();
    }

    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    let eff_fps = (total_frames as f64) / (ms / 1000.0).max(1e-6);
    Ok(MapRenderResult {
        ok: true,
        output_path: out_mp4
            .map(|p| p.to_string_lossy().to_string())
            .unwrap_or_else(|| "pipe:1".to_string()),
        width: w,
        height: h,
        frames_rendered: total_frames,
        elapsed_ms: (ms * 100.0).round() / 100.0,
        effective_fps: (eff_fps * 100.0).round() / 100.0,
        lang: scene.lang.clone(),
        show_vn_islands: scene.show_vn_islands,
    })
}

fn self_anim_dur(raw_spec: &Value, dur: f64) -> f64 {
    let req = raw_spec
        .get("anim_duration_sec")
        .and_then(|v| v.as_f64())
        .unwrap_or(dur * 0.78);
    req.max(1.0).min((dur - 0.25).max(1.0))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_trans_pacific_shortest_delta_wraps_eastward() {
        // Tokyo (139.69 E) -> San Francisco (-122.42 W) should go +97.89 deg East across Pacific, NOT -262.11 West!
        let d = shortest_lon_delta(139.69, -122.42);
        assert!((d - 97.89).abs() < 0.02, "got {d}");
    }

    #[test]
    fn test_international_waiver_vs_vi_sovereignty_guard() {
        let atlas = WorldAtlas {
            countries: Vec::new(),
            relief: None,
        };
        // Vietnam market rejects show_vn_islands: false
        let bad_vi = json!({ "target_market": "vi", "show_vn_islands": false });
        assert!(PreparedMapScene::build(&bad_vi, &atlas).is_err());

        // International / Japanese / Polish / German market defaults show_vn_islands to false cleanly
        let ok_ja = json!({ "target_market": "ja", "map_standard": "international" });
        let sc_ja = PreparedMapScene::build(&ok_ja, &atlas).expect("valid ja map");
        assert!(!sc_ja.show_vn_islands);
        assert_eq!(sc_ja.lang, "ja");
    }
}
