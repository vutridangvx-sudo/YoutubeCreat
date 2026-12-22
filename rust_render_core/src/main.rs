use clap::{Parser, Subcommand};
use rust_render_core::canvas::{resolve_default_fonts_dir, shared_font_db};
use rust_render_core::charts::{
    SUPPORTED_CHART_MODES, render_chart_still_png, render_chart_video_or_raw,
};
use rust_render_core::compositions::AVAILABLE_COMPOSITIONS;
use rust_render_core::map_engine::{
    render_map_still_png, render_map_video_or_raw, resolve_default_maps_dir, shared_world_atlas,
};
use rust_render_core::math::{compute_rational_sample_plan, parse_fps_rational};
use rust_render_core::overlays::{
    SUPPORTED_OVERLAY_MODES, render_overlay_still_png, render_overlay_video_or_raw,
};
use rust_render_core::parallax::render_parallax_mp4;
use rust_render_core::pipeline::{RenderJobConfig, render_still_png, render_video_clip};
use rust_render_core::qa::audit_media_file;
use serde_json::{Value, json};
use std::path::{Path, PathBuf};

#[derive(Parser, Debug)]
#[command(
    name = "rust_render_core",
    version,
    about = "Zero-Browser Broadcast Motion, Charts, RGBA Overlays, International Cartography, 2.5D Bilinear Parallax & Perceptual QA"
)]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand, Debug)]
enum Commands {
    /// Check engine status, loaded local fonts, GIS world atlas, and supported modes
    Check {
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
        #[arg(long)]
        maps_dir: Option<PathBuf>,
    },
    /// Render a motion-graphics composition straight to MP4 (timescale=30000) or VP9-Alpha WebM
    Render {
        #[arg(long)]
        composition: String,
        #[arg(long, default_value = "{}")]
        props: String,
        #[arg(long, default_value_t = 3.5)]
        duration: f64,
        #[arg(long, default_value_t = 1080)]
        width: u32,
        #[arg(long, default_value_t = 1920)]
        height: u32,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 3)]
        shutter_samples: usize,
        #[arg(long)]
        transparent: bool,
        #[arg(long, default_value_t = true)]
        self_heal: bool,
        #[arg(long)]
        no_self_heal: bool,
        #[arg(long)]
        force_cpu: bool,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a single still frame to PNG (< 50 ms cold-start)
    Still {
        #[arg(long)]
        composition: String,
        #[arg(long, default_value = "{}")]
        props: String,
        #[arg(long, default_value_t = 30)]
        frame: u32,
        #[arg(long, default_value_t = 3.5)]
        duration: f64,
        #[arg(long, default_value_t = 1080)]
        width: u32,
        #[arg(long, default_value_t = 1920)]
        height: u32,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value_t = 0.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 1)]
        shutter_samples: usize,
        #[arg(long)]
        transparent: bool,
        #[arg(long)]
        no_self_heal: bool,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render an international/documentary animated map directly to MP4 (timescale=30000)
    MapRender {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 5.0)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 2)]
        shutter_samples: usize,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        maps_dir: Option<PathBuf>,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a single map preview PNG at normalized progress `[0.0..1.0]`
    MapStill {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 1.0)]
        progress: f64,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        maps_dir: Option<PathBuf>,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Stream raw RGBA8 map animation frames directly over stdout
    MapRaw {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 5.0)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 2)]
        shutter_samples: usize,
        #[arg(long)]
        maps_dir: Option<PathBuf>,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a Strict Chart Grammar clip (`bar_chart`, `line_chart`, `donut_breakdown`, `sankey_flow`) to MP4/WebM
    ChartRender {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 4.0)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 2)]
        shutter_samples: usize,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a Strict Chart Grammar preview PNG at normalized progress `[0.0..1.0]`
    ChartStill {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 1.0)]
        progress: f64,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Stream raw RGBA8 chart frames directly over stdout (for `iter_web_chart_rgba`)
    ChartRaw {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 4.0)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 2)]
        shutter_samples: usize,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a broadcast RGBA tactical/editorial overlay (`spec_counter`, `versus_split`, `reticle_stat`, `dossier_highlight`) to WebM/MP4
    OverlayRender {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 3.5)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 2)]
        shutter_samples: usize,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a single RGBA tactical/editorial overlay PNG at `timestamp_sec`
    OverlayStill {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 1.5)]
        timestamp: f64,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long)]
        out: PathBuf,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Stream raw RGBA8 tactical/editorial overlay frames directly over stdout (for `iter_kinetic_overlay_rgba`)
    OverlayRaw {
        #[arg(long)]
        spec: String,
        #[arg(long, default_value_t = 3.5)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 2)]
        shutter_samples: usize,
        #[arg(long)]
        fonts_dir: Option<PathBuf>,
    },
    /// Render a subpixel-bilinear 2.5D depth-parallax MP4 with 180° Linear-Light Motion Blur
    Parallax {
        #[arg(long)]
        image: PathBuf,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value_t = 4.0)]
        duration: f64,
        #[arg(long, default_value_t = 30)]
        fps: u32,
        #[arg(long, default_value_t = 1920)]
        width: u32,
        #[arg(long, default_value_t = 1080)]
        height: u32,
        #[arg(long = "move", default_value = "push_in")]
        camera_move: String,
        #[arg(long, default_value_t = 0.028)]
        strength: f64,
        #[arg(long, default_value_t = 0.065)]
        zoom: f64,
        #[arg(long)]
        depth_map: Option<PathBuf>,
        #[arg(long)]
        no_grain: bool,
        #[arg(long, default_value_t = 180.0)]
        shutter_angle: f64,
        #[arg(long, default_value_t = 3)]
        shutter_samples: usize,
    },
    /// Run Perceptual Broadcast QA (WCAG/clipping/75-20-5 red cap/border bleed/flicker/EBU R128)
    Audit {
        #[arg(long)]
        video: PathBuf,
        #[arg(long)]
        audio: Option<PathBuf>,
        #[arg(long, default_value_t = 16)]
        max_samples: usize,
        #[arg(long)]
        strict_exit: bool,
    },
    /// Compute exact rational telescoping audio sample boundaries (< 1 sample drift over 60+ min)
    AudioDrift {
        #[arg(long)]
        segments: String,
        #[arg(long, default_value_t = 48000)]
        sample_rate: u32,
        #[arg(long, default_value_t = 30.0)]
        fps: f64,
        #[arg(long)]
        fps_num: Option<u32>,
        #[arg(long)]
        fps_den: Option<u32>,
    },
}

fn load_json_arg(raw: &str) -> Result<Value, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(json!({}));
    }
    let p = Path::new(trimmed);
    if p.is_file() {
        let content = std::fs::read_to_string(p)
            .map_err(|e| format!("Failed reading JSON file {}: {e}", p.display()))?;
        let clean = content.strip_prefix('\u{feff}').unwrap_or(&content);
        serde_json::from_str(clean).map_err(|e| format!("Invalid JSON in {}: {e}", p.display()))
    } else {
        serde_json::from_str(trimmed).map_err(|e| format!("Invalid inline JSON: {e}"))
    }
}

fn main() {
    let cli = Cli::parse();
    let is_raw_pipe = matches!(
        cli.command,
        Commands::MapRaw { .. } | Commands::ChartRaw { .. } | Commands::OverlayRaw { .. }
    );
    match run_cli(cli) {
        Ok(val) => {
            if !is_raw_pipe {
                println!(
                    "{}",
                    serde_json::to_string_pretty(&val).unwrap_or_else(|_| "{}".to_string())
                );
            }
        }
        Err((code, msg)) => {
            eprintln!(
                "{}",
                serde_json::to_string_pretty(&json!({ "ok": false, "error": msg }))
                    .unwrap_or_else(|_| msg)
            );
            std::process::exit(code);
        }
    }
}

fn run_cli(cli: Cli) -> Result<Value, (i32, String)> {
    match cli.command {
        Commands::Check { fonts_dir, maps_dir } => {
            let f_dir = fonts_dir.unwrap_or_else(resolve_default_fonts_dir);
            let m_dir = maps_dir.unwrap_or_else(resolve_default_maps_dir);
            let db = shared_font_db(Some(&f_dir), true);
            let face_count = db.faces().count();
            let atlas_count = shared_world_atlas(Some(&m_dir))
                .map(|a| a.countries.len())
                .unwrap_or(0);
            Ok(json!({
                "ready": face_count > 0,
                "engine": "rust_render_core",
                "version": rust_render_core::version(),
                "fonts_dir": f_dir.to_string_lossy(),
                "loaded_font_faces": face_count,
                "maps_dir": m_dir.to_string_lossy(),
                "atlas_countries": atlas_count,
                "compositions": AVAILABLE_COMPOSITIONS,
                "chart_modes": SUPPORTED_CHART_MODES,
                "overlay_modes": SUPPORTED_OVERLAY_MODES,
                "capabilities": [
                    "compositions",
                    "strict_charts_4",
                    "tactical_rgba_overlays",
                    "map_zoom_international_25d",
                    "depth_parallax_bilinear",
                    "perceptual_qa",
                    "rational_audio_drift"
                ],
            }))
        }
        Commands::Render {
            composition,
            props,
            duration,
            width,
            height,
            fps,
            out,
            shutter_angle,
            shutter_samples,
            transparent,
            self_heal,
            no_self_heal,
            force_cpu,
            fonts_dir,
        } => {
            let props_val = load_json_arg(&props).map_err(|e| (2, e))?;
            let cfg = RenderJobConfig {
                composition,
                props: props_val,
                width,
                height,
                fps,
                duration_sec: duration,
                out_path: out,
                shutter_angle_deg: shutter_angle,
                shutter_samples,
                transparent,
                self_heal: self_heal && !no_self_heal,
                force_cpu_encode: force_cpu,
                fonts_dir,
            };
            let res = render_video_clip(&cfg).map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::Still {
            composition,
            props,
            frame,
            duration,
            width,
            height,
            fps,
            out,
            shutter_angle,
            shutter_samples,
            transparent,
            no_self_heal,
            fonts_dir,
        } => {
            let props_val = load_json_arg(&props).map_err(|e| (2, e))?;
            let cfg = RenderJobConfig {
                composition,
                props: props_val,
                width,
                height,
                fps,
                duration_sec: duration,
                out_path: out,
                shutter_angle_deg: shutter_angle,
                shutter_samples,
                transparent,
                self_heal: !no_self_heal,
                force_cpu_encode: true,
                fonts_dir,
            };
            let (p, ms, heal) = render_still_png(&cfg, frame).map_err(|e| (1, e))?;
            Ok(json!({
                "ok": true,
                "output_path": p.to_string_lossy(),
                "frame": frame,
                "elapsed_ms": (ms * 100.0).round() / 100.0,
                "self_heal": heal,
            }))
        }
        Commands::MapRender {
            spec,
            duration,
            fps,
            width,
            height,
            shutter_angle,
            shutter_samples,
            out,
            maps_dir,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            let res = render_map_video_or_raw(
                &spec_val,
                duration,
                fps,
                width,
                height,
                shutter_angle,
                shutter_samples,
                Some(&out),
                false,
                maps_dir.as_deref(),
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::MapStill {
            spec,
            progress,
            width,
            height,
            out,
            maps_dir,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            let res = render_map_still_png(
                &spec_val,
                progress,
                width,
                height,
                &out,
                maps_dir.as_deref(),
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::MapRaw {
            spec,
            duration,
            fps,
            width,
            height,
            shutter_angle,
            shutter_samples,
            maps_dir,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            render_map_video_or_raw(
                &spec_val,
                duration,
                fps,
                width,
                height,
                shutter_angle,
                shutter_samples,
                None,
                true,
                maps_dir.as_deref(),
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            Ok(json!({ "ok": true }))
        }
        Commands::ChartRender {
            spec,
            duration,
            fps,
            width,
            height,
            shutter_angle,
            shutter_samples,
            out,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            let res = render_chart_video_or_raw(
                &spec_val,
                duration,
                fps,
                width,
                height,
                shutter_angle,
                shutter_samples,
                Some(&out),
                false,
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::ChartStill {
            spec,
            progress,
            width,
            height,
            out,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            let res = render_chart_still_png(
                &spec_val,
                progress,
                width,
                height,
                &out,
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::ChartRaw {
            spec,
            duration,
            fps,
            width,
            height,
            shutter_angle,
            shutter_samples,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            render_chart_video_or_raw(
                &spec_val,
                duration,
                fps,
                width,
                height,
                shutter_angle,
                shutter_samples,
                None,
                true,
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            Ok(json!({ "ok": true }))
        }
        Commands::OverlayRender {
            spec,
            duration,
            fps,
            width,
            height,
            shutter_angle,
            shutter_samples,
            out,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            let res = render_overlay_video_or_raw(
                &spec_val,
                duration,
                fps,
                width,
                height,
                shutter_angle,
                shutter_samples,
                Some(&out),
                false,
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::OverlayStill {
            spec,
            timestamp,
            width,
            height,
            out,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            let res = render_overlay_still_png(
                &spec_val,
                timestamp,
                width,
                height,
                &out,
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::OverlayRaw {
            spec,
            duration,
            fps,
            width,
            height,
            shutter_angle,
            shutter_samples,
            fonts_dir,
        } => {
            let spec_val = load_json_arg(&spec).map_err(|e| (2, e))?;
            render_overlay_video_or_raw(
                &spec_val,
                duration,
                fps,
                width,
                height,
                shutter_angle,
                shutter_samples,
                None,
                true,
                fonts_dir.as_deref(),
            )
            .map_err(|e| (1, e))?;
            Ok(json!({ "ok": true }))
        }
        Commands::Parallax {
            image,
            out,
            duration,
            fps,
            width,
            height,
            camera_move,
            strength,
            zoom,
            depth_map,
            no_grain,
            shutter_angle,
            shutter_samples,
        } => {
            let res = render_parallax_mp4(
                &image,
                &out,
                duration,
                fps,
                width,
                height,
                &camera_move,
                strength,
                zoom,
                depth_map.as_deref(),
                !no_grain,
                shutter_angle,
                shutter_samples,
            )
            .map_err(|e| (1, e))?;
            serde_json::to_value(res).map_err(|e| (1, e.to_string()))
        }
        Commands::Audit {
            video,
            audio,
            max_samples,
            strict_exit,
        } => {
            let rep =
                audit_media_file(&video, audio.as_deref(), max_samples).map_err(|e| (1, e))?;
            let val = serde_json::to_value(&rep).map_err(|e| (1, e.to_string()))?;
            if strict_exit && !rep.passed {
                println!(
                    "{}",
                    serde_json::to_string_pretty(&val).unwrap_or_else(|_| "{}".to_string())
                );
                std::process::exit(2);
            }
            Ok(val)
        }
        Commands::AudioDrift {
            segments,
            sample_rate,
            fps,
            fps_num,
            fps_den,
        } => {
            let seg_val = load_json_arg(&segments).map_err(|e| (2, e))?;
            let (def_num, def_den) = parse_fps_rational(fps);
            let num = fps_num.unwrap_or(def_num).max(1);
            let den = fps_den.unwrap_or(def_den).max(1);

            let arr = seg_val
                .as_array()
                .ok_or_else(|| (2, "`--segments` must be a JSON array of frame counts or seconds".to_string()))?;
            let mut frame_counts = Vec::with_capacity(arr.len());
            for item in arr {
                if let Some(u) = item.as_u64() {
                    frame_counts.push(u);
                } else if let Some(f) = item.as_f64() {
                    let fr = ((f * (num as f64)) / (den as f64)).round().max(1.0) as u64;
                    frame_counts.push(fr);
                } else if let Some(obj_fr) = item.get("frames").and_then(|v| v.as_u64()) {
                    frame_counts.push(obj_fr);
                } else if let Some(obj_dur) = item.get("duration").and_then(|v| v.as_f64()) {
                    let fr = ((obj_dur * (num as f64)) / (den as f64)).round().max(1.0) as u64;
                    frame_counts.push(fr);
                }
            }
            let rep = compute_rational_sample_plan(&frame_counts, sample_rate, num, den);
            serde_json::to_value(rep).map_err(|e| (1, e.to_string()))
        }
    }
}
