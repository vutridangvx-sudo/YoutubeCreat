pub mod canvas;
pub mod charts;
pub mod compositions;
pub mod map_engine;
pub mod math;
pub mod overlays;
pub mod parallax;
pub mod pipeline;
pub mod qa;
pub mod theme;

pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}
