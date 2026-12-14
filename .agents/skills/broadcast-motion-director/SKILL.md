---
name: broadcast-motion-director
description: >-
  Direct and craft broadcast-grade editorial motion graphics for d:\social-video-pipeline
  (Remotion, Playwright HTML/ECharts, Map Animator, and RGBA overlays) to eliminate
  generic AI-slop visuals. Use whenever upgrading video graphics, redesigning Remotion
  compositions, improving editorial_graphics.py / doc_templates/renderer.html /
  web_graphics.py, setting motion art direction, fixing stiff transitions, or when
  the user asks to make graphics look editorial, cinematic, "less AI-generated",
  "sửa đồ họa", "bớt mùi AI", "đồ họa đẹp hơn", "nâng cấp đồ họa", or "chỉnh motion".
  Do NOT use for pure text scriptwriting or raw video reupping without motion design.
---

# Broadcast Motion Director (`d:\social-video-pipeline`)

Giám đốc nghệ thuật và chuẩn hóa chuyển động chuyên biệt cho toàn bộ pipeline dựng video tại `d:\social-video-pipeline`. Mục tiêu cốt lõi: thay thế thẩm mỹ "AI SaaS dashboard" rời rạc bằng ngôn ngữ hình ảnh **Editorial / Documentary chuẩn phát sóng** (Bloomberg Businessweek × Vox × The Economist), thống nhất trên mọi engine trong repo.

**Nguyên tắc tối thượng:** Khóa ngôn ngữ chuyển động (*Motion Language Spec*) trước khi viết code -> Cắt bỏ mọi chi tiết AI thừa (*Restraint Gate*) -> Render frame tĩnh và kiểm tra bằng mắt thật (`read_file`) trước khi bàn giao.

---

## 1. Bảng Định Tuyến Engine Đồ Họa (`Engine Routing Matrix`)

Chọn đúng engine cho từng loại cảnh thay vì ép một công cụ làm mọi thứ:

| Nhu cầu hình ảnh | Engine ưu tiên trong repo | Ghi chú kỹ thuật bắt buộc |
| :--- | :--- | :--- |
| Motion graphics HTML/CSS/GSAP hiện đại, overlay VP9 alpha đè lên B-roll, cảnh khoa học/vũ trụ `explainer_motion_2d`, hoặc bản đồ tuyến đường quốc tế cho kênh ngoại (`ja`, `pl`...) | `hyperframes/` via [hyperframes_renderer.py](file:///d:/social-video-pipeline/src/hyperframes_renderer.py) | Dùng 9 template offline cục bộ (`editorial_overlay_card`, `evidence_loupe_overlay`, `sync_playhead_overlay`, `metric_comparison`, `intl_corridor_map`, `cosmos_deep_card`, `living_dossier_card`, `causal_flow_diagram`, `editorial_motion_story`) kèm `hyperframes/vendor/gsap.min.js` + `motion_math.js` (`monotone`, `mulberry32`, `worldToScreen`, `window.TEXTS`, `window.EV`); xuất `webm` (`ALPHA_MODE=1`) cho overlay và `mp4` chuẩn hóa `timescale=30000` cho full-frame; **khóa chặn bản đồ HyperFrames riêng cho thị trường `vi`**, mở tự do cho kênh ngoại |
| Title card, chỉ số nhảy (`MetricCounter`), trích dẫn (`QuoteCard`), dòng thời gian (`TimelineMilestone`), composite React | `remotion/` via [remotion_renderer.py](file:///d:/social-video-pipeline/src/remotion_renderer.py) | Dùng `remotion/src/theme.ts`, `<OffthreadVideo>`, font cục bộ `BeVietnamPro` |
| Card báo chí, hồ sơ tài liệu, layout editorial phức tạp 16:9 / 9:16 | [editorial_graphics.py](file:///d:/social-video-pipeline/src/editorial_graphics.py) & [renderer.html](file:///d:/social-video-pipeline/src/doc_templates/renderer.html) | Palette `#F7F5F0` hoặc `#141413`, virtual-clock cubic/quartic easing |
| Biểu đồ động (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`) | [web_graphics.py](file:///d:/social-video-pipeline/src/web_graphics.py) | Apache ECharts + Rough.js + grain PNG nhẹ, tránh dark neon |
| Bản đồ địa chính trị, zoom tuyến đường, khu vực Biển Đông / Châu Á | [map_animator.py](file:///d:/social-video-pipeline/src/map_animator.py) hoặc [doc_renderer.py](file:///d:/social-video-pipeline/src/doc_renderer.py) | **Bắt buộc** engine vector nội bộ có đầy đủ **Hoàng Sa & Trường Sa** |
| Chỉ số telemetry RGBA đè trực tiếp lên B-roll động (`spec_counter`, `versus_split`, `reticle_stat`, `dossier_highlight` giấy xé `tactile_doc_dark`) | [tactical_graphics.py](file:///d:/social-video-pipeline/src/tactical_graphics.py) | Gọn nhẹ, đặt đúng `spoken_anchor`, tránh vùng safe-zone phụ đề (`y <= 820px` với kênh Nhật) |
| Chuyển ảnh tĩnh minh họa / sa bàn (`source_image_path`) thành cảnh quay 2.5D có chiều sâu thật (local ONNX nhẹ, `$0` API video) | [depth_parallax.py](file:///d:/social-video-pipeline/src/depth_parallax.py) tích hợp sẵn trong `video_builder.py` | **Agent tự động gắn** `"parallax_move": "push_in" \| "pull_out" \| "truck_left" \| "truck_right" \| "orbit_subtle"` cho các shot `source_image_path` (trừ `framing: "blurred_frame"`) để tránh cảm giác slideshow phẳng; người dùng không cần nhắc tay |
| Làm nét ảnh tư liệu mờ (`realesrgan-ncnn-vulkan`), tách nền chủ thể cho Thumbnail & mặt nạ tiền cảnh cho 2.5D parallax (`rembg`) | [image_studio_tools.py](file:///d:/social-video-pipeline/src/image_studio_tools.py) (tự kích hoạt qua `video_builder.py`, `depth_parallax.py`, `playwright_thumbnail.py`) | Tự động upscale ảnh `< 1280×720` (`auto_upscale: true`), tách cutout sạch từ `cutout_source_path`, và trộn mask chủ thể vào bản đồ độ sâu (`parallax_subject_mask: true`); giữ cache cục bộ theo từng tập |

---

## 2. Quy Trình Đạo Diễn & Triển Khai 5 Bước

### Bước 1: Khóa Motion Language Spec
Đọc [art-direction-tokens.md](./references/art-direction-tokens.md) và chốt 4 thông số ngay đầu task:
1. **Tone Cell:** Chọn 1 ô trong ma trận *Calm↔Kinetic × Soft↔Sharp* (mặc định cho bình luận/kinh tế: **Calm–Sharp**).
2. **Palette duy nhất:** Chọn `editorial_print` (`#F7F5F0` + `#16263A` + `#D4952A`), `tactile_doc_dark` (`#141413` + `#EDE9DF` + `#D8A23A`), hoặc `archival_dossier` (`#EFECE4` + `#1E1D1B` + `#E8C547`). Tối đa **1 Hero Accent** mỗi khung hình.
3. **Typography cục bộ:** Chỉ dùng `BeVietnamPro`, `InterTight`, `SpaceGrotesk`, `IBMPlexMono` từ `assets/fonts/` hoặc `remotion/public/fonts/`.
4. **Ngăn xếp 5 lớp:** `Tactile Ground -> Media -> Editorial Type/Graphics -> Color Grade -> Grain + Soft Vignette`.

### Bước 2: Cổng Kiểm Duyệt Chống "Mùi AI" (Restraint & Anti-AI-Slop Gate)
Từ chối và refactor ngay nếu phát hiện các dấu hiệu sau trong template hoặc component:
- Nền gradient xanh-đen lạnh (`#0D131F → #070A10`) kèm lưới tọa độ `64px` kiểu cyber dashboard.
- Thẻ kính bo tròn to (`borderRadius >= 20px`), hai hộp KPI đối đầu tối thẫm bo góc to nhấp nháy chữ neon xanh/đỏ bằng kích thước nhau (không có trục/tỷ lệ hình học), hoặc pill badge gắn chấm phát sáng (`boxShadow` neon).
- Dùng emoji làm icon thay cho nét vẽ vector đơn sắc.
- Hiệu ứng `opacity`-only fade, nội suy `linear`, các khối bay vào đồng thời không có stagger, hoặc hiệu ứng nhấp nhô vô nghĩa (`idle wobble / float`).
- **Tự chế biểu đồ lạ mắt (Strict Chart Grammar):** Chỉ cho phép 4 dạng biểu đồ kinh điển đọc hiểu dưới 1 giây (*Bar Chart* thanh ngang/cột đứng gốc `0` tỷ lệ thật, *Donut / 100% Stacked Bar*, *Line Chart*, *Simple 2-Step Flow*). Cấm cặp thẻ số KPI vô hồn tách rời tỷ lệ, lưới ô đánh số (`numbered grid` kiểu tờ lịch/bàn phím / `unit_grid`), 3D méo tỷ lệ, radar.
- **Cổng Quyết Định "Biểu Đồ vs Video Quay Thật" (`Chart-vs-Video Meaningfulness Gate`):**
  - **CHỈ vẽ biểu đồ / đồ họa dữ liệu khi video quay thật KHÔNG tự truyền đạt được quan hệ số liệu:** (a) so sánh `>= 2` đại lượng **cùng đơn vị thực chứng** trên trục gốc `0`, (b) tỷ trọng trên tổng `100%`, (c) xu hướng qua `>= 3` mốc thời gian, hoặc (d) đối chiếu trực diện 2 thực thể / bản đồ địa lý (`map_animator.py`).
  - **BẮT BUỘC dùng Video Quay Thật (+ `reticle_stat` / `spec_counter` gọn nếu cần) và CẤM vẽ biểu đồ khi:** chỉ có **1 con số đơn lẻ không có mốc đối chiếu** (ví dụ *"21 tháng"*, *"30.000 linh kiện"*, *"lãi vay 20%"* — **cấm tuyệt đối** sáng tạo quá đà thành dãy `N` ô vuông/thanh tiến độ trang trí kiểu 21 khối vàng giống nhau vô nghĩa), hoặc khi câu thoại đang tả quy mô vật lý, nhà xưởng, hành động con người, xe cộ, đường phố.
  - **Biểu đồ chỉ ở dạng nổi trên video thật (No Detached Chart Slides):** Trên các kênh Video-First, mọi biểu đồ đạt chuẩn (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`, `versus_split`, `spec_counter`, `reticle_stat`) **chỉ được xuất ở dạng lớp nổi RGBA (`kinetic_overlay` với `"theme": "transparent_overlay"`, kèm `"bg_blur": true` nếu nền rối) trực tiếp trên B-roll quay thật (`source_video_path`)** — **không tách riêng** thành shot clip biểu đồ nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`). *(Ngoại lệ duy nhất: bản đồ địa lý `map_zoom` hoặc kênh có `production_archetype: "explainer_motion_2d"`).*
- **Chính sách phụ đề theo cấu hình JSON kênh:** Mặc định **Clean Frame Default** (`burn_subtitles_long: false`, `burn_subtitles_short: false`, xuất `subtitles.srt` rời) cho các kênh `vi` / `pl`; ngoại lệ bật phụ đề telop tiếng Nhật (`burn_subtitles_long/short: true` trong JSON kênh) cho các kênh thị trường `ja`.

### Bước 3: Áp Dụng Chuyển Động Có Đà & Nhịp (Momentum & Craft)
Đọc [motion-craft-patterns.md](./references/motion-craft-patterns.md) trước khi viết animation:
- **Tối đa 2 easing toàn phim:** 1 đường vào (`cubic-bezier(0.22, 1, 0.36, 1)` hoặc `spring` không nảy lố) và 1 đường ra nhanh hơn (`~65–75%` thời lượng vào).
- **Masked Waterfall Entry:** Chữ tiêu đề/kicker trồi lên từ mask `overflow: hidden`, stagger `3–5 frames` (`45–70ms`), không mờ đục kéo dài.
- **Sustained-Motion Routes:** Khoảng giữa cảnh phải sống bằng *Staged Reveals* (khớp `spoken_anchor`), *Camera with Intent*, hoặc *Sequenced Data Life* — kèm khoảng lặng `0.3–0.6s` trước điểm nhấn chính.
- **Cut-the-Curve Continuity:** Nối cảnh dựa trên vector và dấu scale đồng nhất (`Forward` hoặc `Inverse Zoom-Through`), tránh đứng khựng rồi fade kiểu slide.

### Bước 4: Tôn Trọng Bất Biến Của Pipeline (`d:\social-video-pipeline`)
- **Chủ quyền Bản đồ theo `target_market`:** Với kênh thị trường `vi` (Nghị định 14/2022/NĐ-CP), mọi bản đồ có Việt Nam/Biển Đông/Đông Nam Á/Châu Á/Thế giới **bắt buộc** hiển thị rõ **Quần đảo Hoàng Sa & Quần đảo Trường Sa** (`show_vn_islands: true`); với kênh thị trường nước ngoài (`ja`, `pl`...), dùng chuẩn quốc tế (`map_standard: "international"`, `show_vn_islands: false`). Tuyệt đối không dùng AI sinh ảnh vẽ bản đồ; luôn dùng `map_animator.py` hoặc `doc_renderer.py`.
- **Cách ly nguồn dự án (`project_isolation.py`):** Không đọc, sao chép hoặc tham chiếu video/ảnh từ thư mục `runs\` của tập/dự án khác.
- **Chuẩn ký hiệu Tiếng Việt & Dấu thanh:** Hiển thị số liệu bằng ký tự chuẩn (`%`, `$`, `€`, `°C`, `m²`) trên đồ họa và phụ đề; giữ `line-height >= 1.08` để không cắt dấu chồng tiếng Việt.
- **Tận dụng Incremental Cache (`_cache\`):** Khi chỉnh sửa cục bộ, chạy lại `video_builder.py` giữ nguyên `_cache\` để vá nóng chỉ segment vừa sửa (không xóa `_cache\` giữa các vòng tinh chỉnh).

### Bước 5: Nghiệm Thu Trực Quan Bắt Buộc (Visual Frame QA Loop)
Không bao giờ bàn giao code đồ họa khi chưa nhìn tận mắt khung hình thật:
1. Render 3–4 frame đại diện (vào cảnh, cao trào, chuyển/thoát cảnh):
   - Với Remotion:
     ```powershell
     npx --prefix "d:\social-video-pipeline\remotion" remotion still src/index.ts <CompId> "<out_png>" --frame <N> --overwrite
     ```
   - Với video MP4 đã xuất:
     ```powershell
     ffmpeg -v error -ss <time_sec> -i "<video.mp4>" -frames:v 1 "<out_png>" -y
     ```
2. Dùng `read_file` mở trực tiếp từng file PNG vừa xuất để soi: lỗi dấu tiếng Việt, khoảng cách `gap`/`margin` bị dính, tràn mép safe-zone `9:16`/`16:9`, lộ 2 màu hero cùng khung, hoặc thứ tự lớp `grain/vignette` đặt sai.
3. Sửa -> Render lại -> Soi lại đến khi sạch hoàn toàn.

---

## 2b. Luật Chặn Lạm Dụng Màu Đỏ & Khóa Khuôn Kênh Lớn (Anti-Red-Overuse & Reference-Anchored Restraint)

Áp dụng **bắt buộc cho mọi kênh** trên `D:\social-video-pipeline`:

1. **Chặn lạm dụng màu đỏ (Tỷ lệ 75 / 20 / 5):**
   - **75% trung tính:** nền tối/giấy báo (`#141413` / `#1E1D1B` / `#F7F5F0`) và chữ chính (`#EDE9DF` / `#152233`).
   - **20% màu nhấn biên tập chủ đạo (Primary Ink):** dùng các tông báo chí điềm tĩnh — **Xanh Cobalt/Navy (`#1D4E89` / `#2E5A88`)**, **Vàng Đồng (`#D8A23A`)**, **Xanh Ngọc/Teal (`#1F6F64`)**, hoặc **Xám Đá (`#767269`)**.
   - **Tối đa `<= 5%` diện tích khung hình & tối đa `<= 25%` số shot đồ họa trong cả video được dùng Đỏ Đất (`#C84B31` / `#C4493A`, CẤM đỏ tươi neon `#FF0000` / `#EF4444`):** Chỉ dùng màu đỏ cho **đúng 1 điểm khủng hoảng / sụt giảm / cảnh báo thật sự** (1 cột đỉnh rủi ro, 1 dấu X, hoặc 1 mũi tên gãy). Tuyệt đối không tô đỏ đồng loạt tiêu đề + khung viền + mũi tên + toàn bộ cột dữ liệu trong cùng một cảnh, và không lặp màu đỏ quá 2 shot liên tiếp.
   - Khi dùng `tactical_graphics.py`, chủ động truyền `accent_rgb` vàng đồng `[216, 162, 58]`, xanh navy `[46, 118, 168]` hoặc xanh ngọc `[52, 168, 134]` thay vì để mặc định màu đỏ đất tràn lan.
2. **Chống đại trà, chống mùi AI & cấm AI tự sáng tạo quá đà:**
   - **Học hỏi & khóa khuôn theo kênh tài liệu lớn** (*NHK Special*, *Nikkei Visual Data*, *Vox*, *Johnny Harris*, *The Economist*, *Bloomberg Originals*, *BATTLECRY* bản tiết chế): chỉ sử dụng các bố cục đã kiểm chứng (biểu đồ 2–4 cột, đường xu hướng, đối chiếu 2 vế, bản đồ tuyến tiến trình, thẻ hồ sơ tối giản), **tuyệt đối không để AI tự bịa bố cục lạ, nhiều lớp hộp lồng hộp, ánh sáng glow, icon/họa tiết trang trí thừa hay chuyển động nhún nhảy**.
   - **1 khung hình = 1 ý thị giác duy nhất:** Đường kẻ mảnh `1–2px`, bo góc nhỏ `2–6px`, chuyển động vào gọn (`0.3–0.45s`) → đứng yên vững cho mắt đọc → ra gọn.
   - **Biểu đồ chỉ ở dạng nổi trên video thật (*Video-Backed Overlay Only — Không tách riêng*):** Trừ bản đồ toàn khung (`map_zoom`) và kênh `explainer_motion_2d`, mọi biểu đồ và thẻ số liệu **bắt buộc** ở dạng nổi qua `kinetic_overlay` (`"theme": "transparent_overlay"` + `source_video_path`, kèm `"bg_blur": true` khi nền rối), **KHÔNG** tách riêng thành slide biểu đồ nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`) và **KHÔNG** ghép ảnh tĩnh mờ/kém chất lượng vào nền đồ họa.

---

## 3. Tài Liệu Tham Chiếu Đính Kèm

- [art-direction-tokens.md](./references/art-direction-tokens.md) — Danh sách cấm AI-slop, 3 bảng màu chuẩn biên tập, cặp font tiếng Việt cục bộ, ngăn xếp 5 lớp, safe zones.
- [motion-craft-patterns.md](./references/motion-craft-patterns.md) — Ma trận tone, chuẩn easing, luật `cut-the-curve`, mẫu code Remotion & Playwright HTML.

---

## 4. Checklist Kiểm Tra Nhanh Trước Khi Chốt

- [ ] Đã khóa 1 bảng màu + tối đa 1 Hero Accent color trên từng khung hình, và tuân thủ trần màu đỏ (`<= 5%` diện tích khung, `<= 25%` số shot đồ họa, không đỏ neon)?
- [ ] Đồ họa đã bám đúng khuôn mẫu kênh tài liệu lớn (tối giản 1 ý/khung, không AI tự sáng tạo quá đà, biểu đồ **chỉ ở dạng nổi trên video thật** với `transparent_overlay` + `bg_blur` chứ không tách riêng, không ghép ảnh tĩnh kém chất lượng)?
- [ ] Đã xóa sạch gradient cyber xanh-đen, lưới `64px`, glow pill, bo góc `28px` và emoji?
- [ ] Không còn `linear` interpolation, `opacity`-only fade hay `idle wobble`?
- [ ] Toàn bộ easing và token tập trung ở theme duy nhất (hoặc CSS `:root`), không hardcode rải rác?
- [ ] Chữ tiếng Việt dùng font cục bộ (`BeVietnamPro`/`InterTight`/`IBMPlexMono`), không bị cắt dấu?
- [ ] Biểu đồ thuộc đúng 4 dạng kinh điển (*Bar*, *Donut / 100% Stacked Bar*, *Line*, *Simple Flow*) đọc hiểu dưới 1 giây, không có lưới ô đánh số?
- [ ] Khung hình sạch mặc định (không đốt thanh phụ đề nguyên văn ở đáy) và tôn trọng safe-zone `9:16` / `16:9`?
- [ ] Mọi bản đồ liên quan Việt Nam/Biển Đông đều dùng engine nội bộ có đủ **Hoàng Sa & Trường Sa**?
- [ ] Đã chạy `python src/hyperframes_renderer.py readcheck` kiểm tra không tràn chữ / không cắt xén và đủ thời lượng đọc trên các ngôn ngữ VI/JA/DE/PL?
- [ ] Đã xuất ảnh tĩnh (`remotion still` hoặc `ffmpeg`) và kiểm tra trực tiếp bằng `read_file`?
