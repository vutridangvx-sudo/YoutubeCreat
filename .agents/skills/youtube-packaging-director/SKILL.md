---
name: youtube-packaging-director
description: >-
  Direct high-CTR, market-localized YouTube Title + Thumbnail packaging across all channels in D:\social-video-pipeline
  (goc_nhin_vu, map_keizai_jp, hokai_keizai_jp, mapa_ekonomii_pl, rozsadny_portfel_pl, kosmos_nauka_pl, and new channels).
  Use whenever drafting title_options, designing thumbnail copy or background image briefs, auditing
  Title-Thumbnail overlap, harvesting competitor thumbnails, improving CTR, or running packaging-first ideation.
---

# YouTube Packaging Director (`youtube-packaging-director`)

Packaging (Thumbnail + Tiêu đề) quyết định **0,5 giây đầu tiên** trên YouTube Home/Browse Feed. Mục tiêu của skill này là thiết kế bộ đôi **Ảnh bìa bản địa hóa theo đúng gu thị giác từng thị trường (VI / JA / PL / Quốc tế) + Tiêu đề Curiosity Gap**, chấm điểm kiểm chứng được bằng `src/packaging_guard.py`.

> **Luật Chống Đồng Phục 1 Khuôn (`Zero Template Monotony`):** Tuyệt đối **KHÔNG** dìm đen 45–50% khung hình bên trái kèm số vàng + hộp tem đỏ nghiêng (`cinematic_drama` cũ) lặp đi lặp lại cho mọi kênh và mọi quốc gia. Mỗi thị trường phải dùng đúng ngôn ngữ thị giác thắng CTR của thị trường đó (xem [`references/ctr_playbook.md`](references/ctr_playbook.md)).

---

## Quy Trình Packaging-First (5 Bước Bắt Buộc)

### Bước 0 — Nghiên Cứu Từ Khóa & Soi Lưới Thumbnail Đối Thủ Thực Chiến (`0 API Key`)
1. **Nghiên cứu từ khóa, công thức tiêu đề & thẻ an toàn:**
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" seo-research --channel <channel_id> --topic "<tu_khoa_chu_de>" --top 8
   ```
2. **Khi mở chủ đề lạ hoặc cần học bố cục thị giác đối thủ:** Kéo lưới Thumbnail thực tế (`thumbs_grid.jpg`) bằng `research-thumbs` rồi dùng `read_file` soi trực tiếp trước khi lên ý tưởng ảnh nền:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-thumbs "https://www.youtube.com/@handle/videos" --max 12
   ```

### Bước 1 — Thiết Kế "Cú Đấm Thị Giác" Sáng Rõ Toàn Khung (`Bright Full-Frame Visual Tension`)
Tuyệt đối tránh cảnh đêm mờ tối xám xịt làm chìm ảnh ở cỡ `168×94px`. Khi tạo ảnh nền bằng `image-generator` (**0 chữ vẽ bằng AI**), ưu tiên **ánh sáng rõ, độ bão hòa màu cao, tương phản nóng–lạnh hoặc phép đối lập vật lý trực diện chiếm 75–85% khung hình**:
- **Thị trường Việt Nam (`goc_nhin_vu` → `vi_vivid_impact`):** Cảnh đời thực/thương trường rực nét, chủ thể/nhân vật/vật thể đặt lớn chiếm trọn khung có rim-light tách nền, chữ 2 tông màu không hộp đặt gọn ở góc dưới trái, kết hợp mũi tên xu hướng phát sáng (`trend_arrow: "down" | "up"`) hoặc khoanh điểm nóng (`focal_xy`).
- **Thị trường Nhật Bản (`hokai_keizai_jp`, `map_keizai_jp` → `ja_jouhou_bold`):** Ưu tiên **ảnh chụp bối cảnh đời thực sáng rõ tràn toàn khung 100% (`full-bleed candid scene`, ví dụ người thật/tiền mặt/hóa đơn/quầy kệ thật như tập `ep08` đạt `4,1% CTR`)** để tách hẳn khỏi nền YouTube Dark Mode `#0F0F0F` — **cấm tạo mảng đen đặc 40–45% nửa trái ảnh nền** và **cấm dùng mũi tên chứng khoán đỏ gấp khúc (`right_overlay.mode: "crash_arrow"`) đè lên tòa nhà kính rập khuôn** (`src/packaging_guard.py` trừ điểm trực tiếp). Nửa phải đặt chủ thể chính sáng nét; nửa trái đặt tối đa 2 dòng chữ thẳng 0° cực đại (`極太ゴシック` Noto Sans JP Black): Dòng 1 Vàng tươi `#FFD400` viền đen dày không hộp + Dòng 2 chữ Trắng `#FFFFFF` trên băng-rôn Đỏ Báo Động `#D90429` (`kicker: ""`, `subline: ""`). Cấm tiền tố ngoặc vuông học thuật `【組織崩壊】`/`【崩壊の構造】` trên Tiêu đề.
- **Thị trường Ba Lan (3 ngách 3 ngôn ngữ thị giác riêng):**
  - Tài chính gia đình (`rozsadny_portfel_pl` → `pl_yellow_bar`): Cảnh căn hộ/hóa đơn ấm sáng + thẻ giá `-1 500 ZŁ` nền tối + thanh băng **Vàng Neon `#FFE600` chữ Đen** cực bắt mắt (chuẩn *Dla Pieniędzy*).
  - Địa kinh tế & Bản đồ (`mapa_ekonomii_pl` → `pl_sticky_map`): Bản đồ sáng toàn khung + **giấy ghi chú vàng dán nghiêng (`karteczka`)** đính ghim đỏ + mũi tên cong chỉ vào vùng nóng (chuẩn *Good Times Bad Times PL*).
  - Khoa học Vũ trụ (`kosmos_nauka_pl` → `cosmic_awe_top`): 90% không gian vũ trụ rực rỡ + chữ **Trắng & Xanh Tinh Vân `#38BDF8` trải ngang đỉnh khung hình**, không dùng hộp tem đỏ giật gân (chuẩn *Astrofaza*).
- **Phóng sự & Bản đồ Quốc tế (`black_strip_callout`):** 85% hình ảnh sáng rõ + dải băng đen đặc ôm sát từng dòng chữ góc dưới trái + mũi tên trắng cong chỉ thẳng vào chi tiết bất thường (chuẩn *RealLifeLore / Johnny Harris*).

### Bước 2 — Tách Vai Tuyệt Đối Giữa Thumbnail và Tiêu Đề (`Two-Role Split`)
Thumbnail và Tiêu đề **không bao giờ nói cùng một câu**:
- **Thumbnail = Kết cục gây sốc / Con số đắt giá / Đối lập thị giác** (nhìn 0,3 giây hiểu ngay *Chuyện gì bất thường đang xảy ra?*).
- **Tiêu đề = Câu hỏi "Vì sao?" / Cơ chế ẩn / Móc tò mò mở** (đọc 1 giây muốn biết *Cơ chế nào dẫn tới kết cục đó?*).

| Hạng mục | Chuẩn Vàng (Target) | Cần loại bỏ ngay |
|---|---|---|
| **Tổng chữ toàn Thumbnail** | **2–6 từ** (Latin) / **7–15 ký tự** (CJK), tối đa 2–3 cụm | Nhồi > 9 từ hoặc đóng hộp đỏ nghiêng giống hệt nhau mọi tập |
| **`subline` trên 16:9** | **Để trống `""`** | Chữ phụ dài nhỏ ở đáy |
| **`kicker`** | Tên chủ thể / móc ngắn (`SAO MICHELIN`, `TẠI SAO?`, `欧州EV`) hoặc **để trống** | Nhãn chuyên mục chung chung (`GIẢI PHẪU KINH TẾ`, `GÓC NHÌN CỦA VŨ`) |
| **Độ trùng Tiêu đề ↔ Thumbnail** | **< 35%** từ khóa nội dung | Lặp nguyên văn chữ chính hoặc lặp lại con số sốc đã nằm to trên ảnh bìa |
| **Độ dài Tiêu đề** | **50–65 ký tự** (Latin, trần mobile 70) / **22–36 ký tự** (JA) | Dài > 70 ký tự bị cắt `...` hoặc mở đầu thụ động (*"Phân tích về..."*) |

### Bước 3 — Viết Đủ 3 Góc A/B Testing Thực Sự Khác Nhau (`title_options`)
Mỗi tập bắt buộc có **3 phương án tiêu đề** nhắm 3 động cơ bấm khác nhau (độ tương đồng `< 62%`), front-load móc câu trong **40 ký tự đầu**:
1. **Góc 1 — Nghịch lý / Câu hỏi mở (Browse/Home)**
2. **Góc 2 — Cơ chế ẩn / Quy luật thực chứng (Evergreen/Search)**
3. **Góc 3 — Trực diện / Phản biện định kiến (CTR đột phá)**

### Bước 4 — Kiểm Định Tự Động & Render Bộ 3 Biến Thể Theo Thị Trường (`--market-ab`)
1. Kiểm tra điểm Packaging CTR (`>= 80/100`):
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\packaging_guard.py" --plan "<path>\script_plan.json"
   ```
2. Để trống `"template"` trong `script_plan.json` (hoặc chọn đúng 1 trong 11 `STUDIO_TEMPLATES`) để hệ thống tự áp dụng mẫu bản địa hóa chuẩn của kênh trong `config/channels/<channel_id>.json`.
   - Hỗ trợ tăng nét & tách chủ thể tự động ([`image_studio_tools.py`](file:///d:/social-video-pipeline/src/image_studio_tools.py)): `thumbnail_builder.py` / `playwright_thumbnail.py` mặc định tự upscale ảnh nền nhỏ hơn chuẩn (`auto_upscale_bg: true`), hỗ trợ `cutout_source_path` (tự tách nền bằng `rembg` vào slot cutout) hoặc `auto_cutout: true` (opt-in tách chủ thể từ ảnh nền).
3. Xuất gói 3 biến thể YouTube **Test & Compare** chuẩn thị trường:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\playwright_thumbnail.py" --plan "<path>\script_plan.json" --market-ab
   ```
4. **Nghiệm thu trực quan bắt buộc (`read_file`):** Xem cả `thumbnail_16x9.jpg` lẫn `thumbnail_16x9_feed_preview.jpg` (hoặc `thumbnail_ab_comparison.jpg`) để xác nhận ở cỡ `168×94px` hình nền sáng rõ, không bị mảng đen nuốt khung, không đè mặt/chủ thể chính và sắc nét 100% dấu Tiếng Việt / Nhật / Ba Lan.
