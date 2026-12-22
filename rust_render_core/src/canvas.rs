//! Zero-Browser 2D Vector & Multi-Script Typography Rasterizer (`tiny-skia` + `cosmic-text`).
//! Loads only local studio `.ttf` fonts (`BeVietnamPro`, `IBMPlexMono`, `NotoSansJP`, `InterTight`)
//! in `< 3 ms` and supports Masked Waterfall (`clip_rect`) without clipping Vietnamese diacritics.

use crate::math::{EDITORIAL_EXIT, Rgba, interpolate_clamped};
use crate::theme::{BroadcastPalette, SafeLayout};
use cosmic_text::{
    Align, Attrs, Buffer, Color as CtColor, Family, FontSystem, Metrics, Shaping, SwashCache, Weight,
    fontdb,
};
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::sync::{Arc, OnceLock};
use tiny_skia::{
    Color as SkColor, FillRule, GradientStop, Paint, PathBuilder, Pixmap, Point, RadialGradient,
    Rect, SpreadMode, Transform,
};

static SHARED_LATIN_FONT_DB: OnceLock<Arc<fontdb::Database>> = OnceLock::new();
static SHARED_CJK_FONT_DB: OnceLock<Arc<fontdb::Database>> = OnceLock::new();

pub fn text_needs_cjk_fonts(s: &str) -> bool {
    s.chars().any(|c| (c as u32) >= 0x2E80)
}

pub fn resolve_default_fonts_dir() -> PathBuf {
    if let Ok(env_dir) = std::env::var("STUDIO_FONTS_DIR") {
        let p = PathBuf::from(env_dir);
        if p.is_dir() {
            return p;
        }
    }
    // Check relative to executable or workspace root `D:\social-video-pipeline\assets\fonts`
    if let Ok(exe) = std::env::current_exe() {
        for anc in exe.ancestors().take(5) {
            let cand = anc.join("assets").join("fonts");
            if cand.is_dir() {
                return cand;
            }
        }
    }
    let cwd_cand = PathBuf::from("assets").join("fonts");
    if cwd_cand.is_dir() {
        return cwd_cand;
    }
    PathBuf::from(r"D:\social-video-pipeline\assets\fonts")
}

pub fn shared_font_db(custom_dir: Option<&Path>, include_cjk: bool) -> Arc<fontdb::Database> {
    if let Some(dir) = custom_dir {
        return Arc::new(build_font_db(dir, include_cjk));
    }
    if include_cjk {
        SHARED_CJK_FONT_DB
            .get_or_init(|| Arc::new(build_font_db(&resolve_default_fonts_dir(), true)))
            .clone()
    } else {
        SHARED_LATIN_FONT_DB
            .get_or_init(|| Arc::new(build_font_db(&resolve_default_fonts_dir(), false)))
            .clone()
    }
}

fn build_font_db(fonts_dir: &Path, include_cjk: bool) -> fontdb::Database {
    let mut db = fontdb::Database::new();
    if fonts_dir.is_dir()
        && let Ok(entries) = std::fs::read_dir(fonts_dir) {
            for entry in entries.flatten() {
                let p = entry.path();
                let ext_ok = p
                    .extension()
                    .and_then(|e| e.to_str())
                    .map(|e| e.eq_ignore_ascii_case("ttf") || e.eq_ignore_ascii_case("otf"))
                    .unwrap_or(false);
                if !ext_ok {
                    continue;
                }
                let fname = p
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or("")
                    .to_ascii_lowercase();
                let is_heavy_cjk = fname.contains("notosansjp") || fname.contains("cjk");
                if is_heavy_cjk && !include_cjk {
                    continue;
                }
                let _ = db.load_font_file(&p);
            }
        }
    if include_cjk {
        // Single-file Korean Hangul fallback on Windows only when CJK/Hangul codepoints exist
        for win_fallback in [r"C:\Windows\Fonts\malgunbd.ttf", r"C:\Windows\Fonts\malgun.ttf"] {
            let p = Path::new(win_fallback);
            if p.is_file() {
                let _ = db.load_font_file(p);
                break;
            }
        }
    }
    db.set_sans_serif_family("Be Vietnam Pro");
    db.set_monospace_family("IBM Plex Mono");
    db
}

pub struct TextEngine {
    pub font_system: FontSystem,
    pub swash_cache: SwashCache,
}

impl TextEngine {
    pub fn new(db: &Arc<fontdb::Database>) -> Self {
        let cloned_db: fontdb::Database = (**db).clone();
        let font_system = FontSystem::new_with_locale_and_db("vi-VN".to_string(), cloned_db);
        let swash_cache = SwashCache::new();
        Self {
            font_system,
            swash_cache,
        }
    }
}

struct WorkerRenderCtx {
    db_ptr: usize,
    width: u32,
    height: u32,
    surface: RenderSurface,
    text_engine: TextEngine,
}

thread_local! {
    static WORKER_RENDER_CTX: RefCell<Option<WorkerRenderCtx>> = const { RefCell::new(None) };
}

/// Executes `f` with a thread-local `(RenderSurface, TextEngine)` cache so `fontdb` is cloned
/// at most once per Rayon worker thread instead of once per frame.
pub fn with_worker_ctx<R>(
    font_db: &Arc<fontdb::Database>,
    width: u32,
    height: u32,
    f: impl FnOnce(&mut RenderSurface, &mut TextEngine) -> R,
) -> R {
    let db_key = Arc::as_ptr(font_db) as usize;
    WORKER_RENDER_CTX.with(|cell| {
        let mut cached = cell.borrow_mut().take();
        let needs_reinit = match cached.as_ref() {
            Some(ctx) => ctx.db_ptr != db_key || ctx.width != width || ctx.height != height,
            None => true,
        };
        if needs_reinit {
            cached = Some(WorkerRenderCtx {
                db_ptr: db_key,
                width,
                height,
                surface: RenderSurface::new(width, height),
                text_engine: TextEngine::new(font_db),
            });
        }
        let mut ctx = cached.expect("initialized worker render ctx");
        let out = f(&mut ctx.surface, &mut ctx.text_engine);
        *cell.borrow_mut() = Some(ctx);
        out
    })
}

#[derive(Clone, Copy, Debug)]
pub enum FontRole {
    Sans,
    Mono,
    Condensed,
}

#[derive(Clone, Copy, Debug)]
pub struct TextStyle {
    pub role: FontRole,
    pub size_px: f32,
    pub line_height_px: f32,
    pub weight: u16,
    pub color: Rgba,
    pub align: Option<Align>,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct TextMetricsBox {
    pub width: f32,
    pub height: f32,
    pub line_count: usize,
}

#[derive(Clone, Copy, Debug)]
pub struct ClipBox {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl ClipBox {
    #[inline]
    pub fn contains(self, px: i32, py: i32) -> bool {
        px >= self.x && py >= self.y && px < self.x + self.w && py < self.y + self.h
    }
}

pub struct RenderSurface {
    pub pixmap: Pixmap,
}

impl RenderSurface {
    pub fn new(width: u32, height: u32) -> Self {
        let pixmap = Pixmap::new(width.max(2), height.max(2)).expect("valid canvas dimensions");
        Self { pixmap }
    }

    #[inline]
    pub fn width(&self) -> u32 {
        self.pixmap.width()
    }

    #[inline]
    pub fn height(&self) -> u32 {
        self.pixmap.height()
    }

    #[inline]
    fn sk_color(c: Rgba) -> SkColor {
        SkColor::from_rgba8(c.r, c.g, c.b, c.a)
    }

    pub fn clear(&mut self, c: Rgba) {
        self.pixmap.fill(Self::sk_color(c));
    }

    pub fn fill_rect(&mut self, x: f32, y: f32, w: f32, h: f32, color: Rgba) {
        if w <= 0.2 || h <= 0.2 || color.a == 0 {
            return;
        }
        if let Some(rect) = Rect::from_xywh(x, y, w, h) {
            let mut paint = Paint::default();
            paint.set_color(Self::sk_color(color));
            paint.anti_alias = true;
            self.pixmap
                .fill_rect(rect, &paint, Transform::identity(), None);
        }
    }

    pub fn fill_rounded_rect(&mut self, x: f32, y: f32, w: f32, h: f32, radius: f32, color: Rgba) {
        if w <= 0.5 || h <= 0.5 || color.a == 0 {
            return;
        }
        let r = radius.clamp(0.0, 0.5 * w.min(h));
        if r <= 0.5 {
            self.fill_rect(x, y, w, h, color);
            return;
        }
        let mut pb = PathBuilder::new();
        let k = 0.552_284_8 * r;
        pb.move_to(x + r, y);
        pb.line_to(x + w - r, y);
        pb.cubic_to(x + w - r + k, y, x + w, y + r - k, x + w, y + r);
        pb.line_to(x + w, y + h - r);
        pb.cubic_to(x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h);
        pb.line_to(x + r, y + h);
        pb.cubic_to(x + r - k, y + h, x, y + h - r + k, x, y + h - r);
        pb.line_to(x, y + r);
        pb.cubic_to(x, y + r - k, x + r - k, y, x + r, y);
        pb.close();
        if let Some(path) = pb.finish() {
            let mut paint = Paint::default();
            paint.set_color(Self::sk_color(color));
            paint.anti_alias = true;
            self.pixmap.fill_path(
                &path,
                &paint,
                FillRule::Winding,
                Transform::identity(),
                None,
            );
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn stroke_rect_borders(
        &mut self,
        x: f32,
        y: f32,
        w: f32,
        h: f32,
        top: Option<(f32, Rgba)>,
        right: Option<(f32, Rgba)>,
        bottom: Option<(f32, Rgba)>,
        left: Option<(f32, Rgba)>,
    ) {
        if let Some((th, col)) = top {
            self.fill_rect(x, y, w, th, col);
        }
        if let Some((th, col)) = bottom {
            self.fill_rect(x, y + h - th, w, th, col);
        }
        if let Some((th, col)) = left {
            self.fill_rect(x, y, th, h, col);
        }
        if let Some((th, col)) = right {
            self.fill_rect(x + w - th, y, th, h, col);
        }
    }

    /// Blends a single straight-RGBA pixel into the premultiplied `tiny-skia` pixmap buffer (`source_over`).
    #[inline]
    pub fn blend_pixel(&mut self, px: i32, py: i32, src: Rgba) {
        if src.a == 0 || px < 0 || py < 0 {
            return;
        }
        let w = self.pixmap.width() as i32;
        let h = self.pixmap.height() as i32;
        if px >= w || py >= h {
            return;
        }
        let idx = ((py as usize) * (w as usize) + (px as usize)) * 4;
        let data = self.pixmap.data_mut();
        let sa = src.a as u32;
        let inv_sa = 255 - sa;
        // Premultiply source
        let sr = (src.r as u32 * sa + 127) / 255;
        let sg = (src.g as u32 * sa + 127) / 255;
        let sb = (src.b as u32 * sa + 127) / 255;

        let dr = data[idx] as u32;
        let dg = data[idx + 1] as u32;
        let db = data[idx + 2] as u32;
        let da = data[idx + 3] as u32;

        data[idx] = (sr + (dr * inv_sa + 127) / 255).min(255) as u8;
        data[idx + 1] = (sg + (dg * inv_sa + 127) / 255).min(255) as u8;
        data[idx + 2] = (sb + (db * inv_sa + 127) / 255).min(255) as u8;
        data[idx + 3] = (sa + (da * inv_sa + 127) / 255).min(255) as u8;
    }

    /// Measures wrapped multi-script text without drawing.
    pub fn measure_text(
        text_engine: &mut TextEngine,
        text: &str,
        max_width: f32,
        style: TextStyle,
    ) -> TextMetricsBox {
        if text.trim().is_empty() {
            return TextMetricsBox::default();
        }
        let metrics = Metrics::new(style.size_px.max(6.0), style.line_height_px.max(style.size_px));
        let mut buffer = Buffer::new(&mut text_engine.font_system, metrics);
        {
            let mut borrowed = buffer.borrow_with(&mut text_engine.font_system);
            borrowed.set_size(Some(max_width.max(20.0)), None);
            let family = match style.role {
                FontRole::Sans => Family::Name("Be Vietnam Pro"),
                FontRole::Mono => Family::Name("IBM Plex Mono"),
                FontRole::Condensed => Family::Name("Barlow Condensed"),
            };
            let attrs = Attrs::new().family(family).weight(Weight(style.weight));
            borrowed.set_text(text, &attrs, Shaping::Advanced, style.align);
            borrowed.shape_until_scroll(false);
        }
        let mut max_w = 0.0_f32;
        let mut lines = 0_usize;
        for run in buffer.layout_runs() {
            lines += 1;
            if run.line_w > max_w {
                max_w = run.line_w;
            }
        }
        TextMetricsBox {
            width: max_w,
            height: (lines as f32) * style.line_height_px.max(style.size_px),
            line_count: lines,
        }
    }

    /// Shapes & rasterizes multi-script text (`Be Vietnam Pro`, `IBM Plex Mono`, CJK fallback)
    /// with optional `ClipBox` for clean Masked Waterfall reveals.
    #[allow(clippy::too_many_arguments)]
    pub fn draw_text(
        &mut self,
        text_engine: &mut TextEngine,
        text: &str,
        x: f32,
        y: f32,
        max_width: f32,
        style: TextStyle,
        clip: Option<ClipBox>,
    ) -> TextMetricsBox {
        if text.trim().is_empty() || style.color.a == 0 {
            return Self::measure_text(text_engine, text, max_width, style);
        }
        let metrics = Metrics::new(style.size_px.max(6.0), style.line_height_px.max(style.size_px));
        let mut buffer = Buffer::new(&mut text_engine.font_system, metrics);
        {
            let mut borrowed = buffer.borrow_with(&mut text_engine.font_system);
            borrowed.set_size(Some(max_width.max(20.0)), None);
            let family = match style.role {
                FontRole::Sans => Family::Name("Be Vietnam Pro"),
                FontRole::Mono => Family::Name("IBM Plex Mono"),
                FontRole::Condensed => Family::Name("Barlow Condensed"),
            };
            let attrs = Attrs::new().family(family).weight(Weight(style.weight));
            borrowed.set_text(text, &attrs, Shaping::Advanced, style.align);
            borrowed.shape_until_scroll(false);
        }

        let mut max_w = 0.0_f32;
        let mut lines = 0_usize;
        for run in buffer.layout_runs() {
            lines += 1;
            if run.line_w > max_w {
                max_w = run.line_w;
            }
        }

        let base_color = CtColor::rgba(style.color.r, style.color.g, style.color.b, style.color.a);
        let ox = x.round() as i32;
        let oy = y.round() as i32;
        let alpha_scale = (style.color.a as u32).min(255);

        {
            let mut borrowed = buffer.borrow_with(&mut text_engine.font_system);
            borrowed.draw(&mut text_engine.swash_cache, base_color, |gx, gy, gw, gh, col| {
                let ca = ((col.a() as u32) * alpha_scale + 127) / 255;
                if ca == 0 {
                    return;
                }
                let px_color = Rgba::new(col.r(), col.g(), col.b(), ca as u8);
                for dy in 0..(gh as i32) {
                    let py = oy + gy + dy;
                    for dx in 0..(gw as i32) {
                        let px = ox + gx + dx;
                        if let Some(cb) = clip
                            && !cb.contains(px, py) {
                                continue;
                            }
                        self.blend_pixel(px, py, px_color);
                    }
                }
            });
        }

        TextMetricsBox {
            width: max_w,
            height: (lines as f32) * style.line_height_px.max(style.size_px),
            line_count: lines,
        }
    }

    /// Draws Layers 1, 2 & Masthead of `EditorialCanvas.tsx` (tactile ground, radial paper/obsidian glow,
    /// top accent strip, masthead header bar) and returns `(content_opacity, content_translate_y)`.
    #[allow(clippy::too_many_arguments)]
    pub fn draw_editorial_canvas_base(
        &mut self,
        text_engine: &mut TextEngine,
        palette: &BroadcastPalette,
        layout: &SafeLayout,
        masthead_left: &str,
        masthead_right: &str,
        strip_color: Rgba,
        frame: f64,
        fps: f64,
        duration_in_frames: u32,
    ) -> (f32, f32) {
        let w = self.width() as f32;
        let h = self.height() as f32;

        self.clear(palette.bg);

        let exit_frames = (0.27 * fps).round().max(6.0);
        let exit_start = (0.4 * fps).round().max((duration_in_frames as f64) - exit_frames);
        let exit_progress = interpolate_clamped(
            frame,
            exit_start,
            duration_in_frames as f64,
            0.0,
            1.0,
            Some(EDITORIAL_EXIT),
        ) as f32;

        let content_opacity = (1.0 - exit_progress).clamp(0.0, 1.0);
        let content_translate_y = -16.0 * layout.scale * exit_progress;

        if !palette.is_transparent {
            // Layer 1: Warm paper / tactile obsidian top radial depth
            let glow_y = if palette.is_dark { 0.24 * h } else { 0.18 * h };
            let radius = 0.65 * w.max(h);
            if let Some(shader) = RadialGradient::new(
                Point::from_xy(0.5 * w, glow_y),
                0.0,
                Point::from_xy(0.5 * w, glow_y),
                radius,
                vec![
                    GradientStop::new(0.0, Self::sk_color(palette.glow_center)),
                    GradientStop::new(1.0, SkColor::from_rgba8(palette.bg.r, palette.bg.g, palette.bg.b, 0)),
                ],
                SpreadMode::Pad,
                Transform::identity(),
            ) {
                let paint = Paint {
                    shader,
                    ..Paint::default()
                };
                if let Some(rect) = Rect::from_xywh(0.0, 0.0, w, h) {
                    self.pixmap
                        .fill_rect(rect, &paint, Transform::identity(), None);
                }
            }

            // Top Editorial Accent Strip
            let strip_h = if layout.is_vertical { 8.0 } else { 6.0 } * layout.scale;
            self.fill_rect(0.0, 0.0, w, strip_h, strip_color);

            // Masthead Header Bar
            let mast_top = (if layout.is_vertical { 48.0 } else { 34.0 }) * layout.scale;
            let mast_font_sz = (if layout.is_vertical { 20.0 } else { 16.0 }) * layout.scale;
            let mast_style = TextStyle {
                role: FontRole::Mono,
                size_px: mast_font_sz,
                line_height_px: mast_font_sz * 1.25,
                weight: 700,
                color: palette.muted.with_opacity(content_opacity),
                align: Some(Align::Left),
            };
            let m_box = self.draw_text(
                text_engine,
                &masthead_left.to_uppercase(),
                layout.padding_x,
                mast_top,
                layout.content_width,
                mast_style,
                None,
            );
            if !masthead_right.trim().is_empty() {
                let right_style = TextStyle {
                    align: Some(Align::Right),
                    ..mast_style
                };
                self.draw_text(
                    text_engine,
                    masthead_right,
                    layout.padding_x,
                    mast_top,
                    layout.content_width,
                    right_style,
                    None,
                );
            }
            let rule_y = mast_top + m_box.height.max(mast_font_sz * 1.2) + 14.0 * layout.scale;
            self.fill_rect(
                layout.padding_x,
                rule_y,
                layout.content_width,
                (1.0 * layout.scale).max(1.0),
                palette.hairline.with_opacity(content_opacity),
            );
        }

        (content_opacity, content_translate_y)
    }

    /// Applies Layer 5a (Optical Monochrome Film Grain) + Layer 5b (Soft Edge Vignette)
    /// and converts premultiplied `tiny-skia` bytes to straight RGBA8 for FFmpeg / PNG.
    pub fn finalize_to_straight_rgba(&self, palette: &BroadcastPalette, frame_seed: u32) -> Vec<u8> {
        let w = self.width() as usize;
        let h = self.height() as usize;
        let src = self.pixmap.data();
        let mut out = vec![0_u8; src.len()];

        let apply_finishing = !palette.is_transparent
            && (palette.grain_opacity > 0.001 || palette.vignette_opacity > 0.001);
        let grain_amp = (palette.grain_opacity * 110.0).round() as i32;
        let vig_strength = palette.vignette_opacity;
        let inv_cx = 2.0 / (w.max(1) as f32);
        let inv_cy = 2.0 / (h.max(1) as f32);
        // Subtle 12fps film grain cadence (updates every 2-3 frames, zero high-freq digital buzz)
        let temporal_salt = (frame_seed / 2).wrapping_mul(0x9E37_79B9);

        for y in 0..h {
            let ny = ((y as f32) * inv_cy - 0.96) / 0.84;
            let ny2 = ny * ny;
            let row_off = y * w * 4;
            for x in 0..w {
                let idx = row_off + x * 4;
                let a = src[idx + 3];
                if a == 0 {
                    continue;
                }
                let (mut r, mut g, mut b) = if a == 255 {
                    (src[idx] as i32, src[idx + 1] as i32, src[idx + 2] as i32)
                } else {
                    let af = a as u32;
                    (
                        ((src[idx] as u32 * 255 + af / 2) / af).min(255) as i32,
                        ((src[idx + 1] as u32 * 255 + af / 2) / af).min(255) as i32,
                        ((src[idx + 2] as u32 * 255 + af / 2) / af).min(255) as i32,
                    )
                };

                if apply_finishing {
                    // Elliptical soft vignette beyond 62% radius (sqrt-free polynomial)
                    let nx = ((x as f32) * inv_cx - 1.0) * (1.0 / 0.88);
                    let dist_sq = nx * nx + ny2;
                    if dist_sq > 0.3844 {
                        let t = ((dist_sq - 0.3844) * 0.95).clamp(0.0, 1.0);
                        let darken = 1.0 - vig_strength * t * t;
                        r = ((r as f32) * darken) as i32;
                        g = ((g as f32) * darken) as i32;
                        b = ((b as f32) * darken) as i32;
                    }

                    if grain_amp > 0 {
                        // Fast Wang hash monochrome grain
                        let mut hsh = ((x as u32).wrapping_mul(374761393))
                            ^ ((y as u32).wrapping_mul(668265263))
                            ^ temporal_salt;
                        hsh = (hsh ^ (hsh >> 13)).wrapping_mul(1274126177);
                        let noise = (((hsh >> 24) as i32) - 128) * grain_amp / 128;
                        r = (r + noise).clamp(0, 255);
                        g = (g + noise).clamp(0, 255);
                        b = (b + noise).clamp(0, 255);
                    }
                }

                out[idx] = r as u8;
                out[idx + 1] = g as u8;
                out[idx + 2] = b as u8;
                out[idx + 3] = a;
            }
        }
        out
    }
}
