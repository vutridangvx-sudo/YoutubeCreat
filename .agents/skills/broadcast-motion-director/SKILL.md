---
name: broadcast-motion-director
description: >-
  Đạo diễn đồ họa chuyển động chuẩn phát sóng (Editorial / Documentary) cho D:\social-video-pipeline
  trên HyperFrames, Remotion, Playwright HTML/ECharts, Map Animator và RGBA overlays. Kích hoạt khi
  thiết kế/nâng cấp đồ họa video, sửa component Remotion, editorial_graphics.py, renderer.html,
  web_graphics.py, tactical_graphics.py, hoặc khử thẩm mỹ AI-slop.
---

# Broadcast Motion Director (`D:\social-video-pipeline`)

Chuẩn hóa ngôn ngữ hình ảnh **Editorial / Documentary** (*Bloomberg Businessweek × Vox × The Economist*) thống nhất trên toàn bộ engine đồ họa của repo: **Khóa Motion Spec → Cắt chi tiết AI-Slop → Render frame thật kiểm tra qua `read_file`**.

---

## 1. Bảng Định Tuyến Engine Đồ Họa (`Engine Routing Matrix`)

| Nhu cầu hình ảnh | Engine ưu tiên | Ghi chú kỹ thuật bắt buộc |
| :--- | :--- | :--- |
| Motion HTML/CSS/GSAP, overlay VP9 alpha đè B-roll, cảnh `explainer_motion_2d`, bản đồ quốc tế kênh ngoại (`ja`, `pl`, `de`...) | `hyperframes/` qua `src/hyperframes_renderer.py` | 9 template cục bộ (`editorial_overlay_card`, `evidence_loupe_overlay`, `sync_playhead_overlay`, `metric_comparison`, `intl_corridor_map`, `cosmos_deep_card`, `living_dossier_card`, `causal_flow_diagram`, `editorial_motion_story`) + `gsap.min.js` + `motion_math.js`; xuất `webm` (`ALPHA_MODE=1`) cho overlay và `mp4` (`timescale=30000`) cho full-frame; **chặn bản đồ HyperFrames trên kênh `vi`** |
| Title card, `MetricCounter`, `QuoteCard`, `TimelineMilestone`, composite React | `remotion/` qua `src/remotion_renderer.py` | Dùng `remotion/src/theme.ts`, `<OffthreadVideo>`, font cục bộ `BeVietnamPro` |
| Card báo chí, hồ sơ tài liệu, layout editorial `16:9` / `9:16` | `src/editorial_graphics.py` & `src/doc_templates/renderer.html` | Palette `#F7F5F0` hoặc `#141413`, virtual-clock cubic/quartic easing |
| Biểu đồ động (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`) | `src/web_graphics.py` | Apache ECharts + Rough.js + grain PNG nhẹ |
| Bản đồ địa chính trị, zoom tuyến đường, khu vực Việt Nam / Biển Đông / Châu Á | `src/map_animator.py` hoặc `src/doc_renderer.py` | Engine vector nội bộ có đầy đủ **Hoàng Sa & Trường Sa** cho kênh `vi` |
| Telemetry RGBA đè B-roll (`spec_counter`, `versus_split`, `reticle_stat`, `dossier_highlight`) | `src/tactical_graphics.py` | Đặt khớp `spoken_anchor`, truyền `accent_rgb` điềm tĩnh, tránh vùng phụ đề (`y ≤ 820px` kênh `ja`) |
| Biến ảnh tĩnh (`source_image_path`) thành cảnh 2.5D có chiều sâu (local ONNX) | `src/depth_parallax.py` (trong `src/video_builder.py`) | Tự gắn `"parallax_move": "push_in" \| "pull_out" \| "truck_left" \| "truck_right" \| "orbit_subtle"` (trừ `framing: "blurred_frame"`) |
| Upscale ảnh mờ (`realesrgan-ncnn-vulkan`), tách nền chủ thể & mask tiền cảnh (`rembg`) | `src/image_studio_tools.py` | Tự upscale ảnh `< 1280×720` (`auto_upscale: true`), tách `cutout_source_path`, trộn `parallax_subject_mask: true` theo cache tập |

---

## 2. Quy Trình Đạo Diễn & Nghiệm Thu 5 Bước

### Bước 1 — Khóa Motion Language Spec
Đọc [`references/art-direction-tokens.md`](./references/art-direction-tokens.md) và chốt 4 thông số đầu phiên:
1. **Tone Cell:** Chọn 1 ô *Calm↔Kinetic × Soft↔Sharp* (mặc định bình luận/kinh tế: **Calm–Sharp**).
2. **Palette duy nhất & Tỷ lệ đỏ `75 / 20 / 5`:** Chọn `editorial_print` (`#F7F5F0` + `#16263A` + `#D4952A`), `tactile_doc_dark` (`#141413` + `#EDE9DF` + `#D8A23A`) hoặc `archival_dossier` (`#EFECE4` + `#1E1D1B` + `#E8C547`). Tối đa **1 Hero Accent/khung**; giữ **75% trung tính**, **20% nhấn điềm tĩnh** (cobalt/brass/teal), tối đa **`≤ 5%` diện tích & `≤ 25%` số shot đồ họa** (không quá 2 shot liên tiếp) dùng Đỏ Đất `#C84B31` / `#C4493A` cho điểm sụt giảm thật (cấm đỏ neon `#FF0000`).
3. **Typography cục bộ:** `BeVietnamPro`, `InterTight`, `SpaceGrotesk`, `IBMPlexMono` (`tabular-nums`), `line-height ≥ 1.08` bảo toàn dấu chồng tiếng Việt, dùng `px` tường minh cho `gap`/`margin`.
4. **Ngăn xếp 5 lớp:** `Tactile Ground → Media → Editorial Type/Graphics → Color Grade → Grain + Soft Vignette`.

### Bước 2 — Cổng Chặn AI-Slop & Biểu Đồ Nổi (`Restraint Gate`)
Đối chiếu chi tiết tại Mục 1 & Mục 6 của [`references/art-direction-tokens.md`](./references/art-direction-tokens.md):
- **Loại bỏ dấu hiệu AI SaaS:** Không gradient xanh-đen `#0D131F` + lưới `64px`, không glassmorphism `borderRadius ≥ 20px`, không glow pill, không emoji icon, không `linear` / `opacity`-only fade hay `idle wobble`. Bám bố cục tài liệu tối giản (`1 khung = 1 ý`, viền `1–2px`, bo góc `2–6px`).
- **Strict Chart Grammar (4 dạng đọc dưới 1 giây):** Chỉ dùng *Bar gốc 0*, *Donut / 100% Stacked Bar*, *Line*, *Simple 2-Step Flow* (`≤ 3` nhánh); cấm `unit_grid` / lưới ô đánh số, cặp hộp KPI đồng kích thước lệch tỷ lệ, 3D, radar.
- **Biểu đồ chỉ nổi trên video thật (`Chart-vs-Video Gate`) & Chống lặp 1 khuôn thẻ (`Template Monoculture Gate`):** Chỉ vẽ biểu đồ khi so sánh `≥ 2` đại lượng cùng đơn vị, tỷ trọng `100%` hoặc chuỗi `≥ 3` mốc (1 con số lẻ phải dùng B-roll thật + `reticle_stat`/`spec_counter`). Trên kênh Video-First, mọi biểu đồ dữ liệu bắt buộc xuất dạng lớp nổi RGBA (`kinetic_overlay` + `"theme": "transparent_overlay"`, `"bg_blur": true` khi nền rối) trên `source_video_path` — không tách slide nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`), trừ `map_zoom` và kênh `explainer_motion_2d`. Cấm dùng lặp 1 mẫu thẻ chữ/thanh tiến trình (như `battlecry_backdrop_progress` / `chapter_card`) quá `55%` tổng shot đồ họa hoặc `≥ 5` lượt liên tiếp mà không xen biểu đồ số liệu chữ lớn (`≥ 42px`); cấm đặt sơ đồ nhiều ô chữ nhỏ (`≥ 68` ký tự) trong `0–25s` đầu (`src/graphics_guard.py` chặn cứng).
- **Phụ đề theo JSON kênh:** Mặc định Clean Frame (`burn_subtitles_long/short: false` + `subtitles.srt` rời) cho `vi`/`pl`/`de`; bật telop (`true`) cho `ja`.

### Bước 3 — Chuyển Động Có Đà & Nhịp (`Momentum & Craft`)
Đọc [`references/motion-craft-patterns.md`](./references/motion-craft-patterns.md) trước khi code animation:
- **Tối đa 2 easing toàn phim:** 1 đường vào (`cubic-bezier(0.22, 1, 0.36, 1)` hoặc `spring` đầm) và 1 đường ra nhanh hơn (`~65–75%` thời lượng vào).
- **Masked Waterfall & Sustained Motion:** Chữ trồi qua mask `overflow: hidden` (stagger `3–5 frames` / `45–70ms`, không cắt dấu tiếng Việt); giữa cảnh giữ nhịp bằng *Staged Reveals* khớp `spoken_anchor` + khoảng lặng `0.3–0.6s` trước điểm nhấn; nối cảnh theo `Cut-the-Curve`.

### Bước 4 — Bất Biến Pháp Lý & Hạ Tầng Pipeline
- **Chủ quyền bản đồ (`target_market`):** Kênh `vi` (NĐ 14/2022/NĐ-CP) bắt buộc hiển thị rõ **Hoàng Sa & Trường Sa** (`show_vn_islands: true`) bằng `src/map_animator.py` hoặc `src/doc_renderer.py` (cấm AI vẽ bản đồ); kênh ngoại dùng `map_standard: "international"` (`show_vn_islands: false`).
- **Cách ly & Cache:** Không trỏ tư liệu ngoài `<episode_root>\sources\` (`src/project_isolation.py`); giữ nguyên `_cache\` giữa các vòng tinh chỉnh để vá nóng nhanh.

### Bước 5 — Nghiệm Thu Trực Quan Bắt Buộc (`readcheck` + Frame QA)
1. Kiểm tra tràn chữ và thời lượng đọc đa ngôn ngữ (VI/JA/DE/PL) khi dùng HyperFrames:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\hyperframes_renderer.py" readcheck
   ```
2. Xuất 3–4 frame tĩnh đại diện (vào cảnh, cao trào, thoát cảnh):
   ```powershell
   npx --prefix "D:\social-video-pipeline\remotion" remotion still src/index.ts <CompId> "<out_png>" --frame <N> --overwrite
   ffmpeg -v error -ss <time_sec> -i "<video.mp4>" -frames:v 1 "<out_png>" -y
   ```
3. Mở từng PNG bằng `read_file` kiểm tra: dấu tiếng Việt không cắt, `gap`/`margin` thoáng, tôn trọng safe-zone `9:16` / `16:9`, đúng 1 Hero Accent + trần đỏ `≤ 5%`, thứ tự `grain/vignette` chuẩn. Sửa và render lại đến khi sạch lỗi.

---

## 3. Tài Liệu Tham Chiếu

- [`references/art-direction-tokens.md`](./references/art-direction-tokens.md) — AI-Slop Ban List, Strict Chart Grammar, 3 bảng màu, font cục bộ, ngăn xếp 5 lớp, safe-zones và luật `75/20/5` + biểu đồ nổi RGBA.
- [`references/motion-craft-patterns.md`](./references/motion-craft-patterns.md) — Ma trận tone, chuẩn easing, `cut-the-curve`, mẫu code Remotion & Playwright HTML.
