# Ánh Xạ Kỹ Thuật Battlecry Sang Engine `D:\social-video-pipeline`

Bảng dưới đây quy định **chính xác JSON spec và engine** khi tái tạo các mẫu đồ họa `@battlecry.khampha` mà vẫn vượt qua 100% cổng kiểm tra `compliance_guard.py`, `graphics_guard.py`, `visual_matcher.py`, `audit-scenes --strict-cuts` và `post_render_qa.py`.

---

## 1. Bảng Chuyển Đổi Màu Theo Kênh (`tactile_doc_dark` vs `editorial_print`)

| Thành phần | Kênh Sáng / Ngày (`editorial_print`, gần Battlecry gốc) | Kênh Tối / Màn Hình Lớn / 40–70 tuổi (`tactile_doc_dark` — như `hokai_keizai_jp`) |
|---|---|---|
| Nền bảng hồ sơ | `#F7F5F0` / `#E4DDD0` (giấy ấm) | `#141413` / `#1E1D1B` (đá obsidian + khung `#222B3B`) |
| Chữ tiêu đề chính | `#152233` (xanh mực đậm) | `#EDE9DF` / `#FFFFFF` (trắng ngà tương phản cao) |
| Nhãn nhấn / Kicker | `#B8292F` / `#C4493A` (ruy-băng đỏ) | `#D8A23A` / `#F5B82E` (vàng đồng hổ phách) hoặc `#C84B31` |
| Số cảnh báo / Tăng vọt | `#B8292F` | `#FF6B57` / `#C84B31` |
| Số tích cực / Giữ ổn định | `#1D6F5B` | `#34D399` / `#2E8B57` |

**Nguyên tắc chọn tự động & Chặn lạm dụng màu đỏ (75 / 20 / 5):**
- Nếu kênh đích đặt `allowed_palettes` ưu tiên dark-mode hoặc phục vụ khán giả 40–70 tuổi xem TV ban đêm (`hokai_keizai_jp`), luôn gắn `"theme": "transparent_overlay"` (cho biểu đồ lồng trên B-roll) hoặc `"tactile_doc_dark"`.
- **Chống tràn lan màu đỏ:** Ưu tiên Vàng đồng (`#D8A23A`), Xanh Cobalt/Navy (`#1D4E89` / `#2E5A88`), Xanh Ngọc (`#1F6F64`) làm màu nhấn chính; chỉ dùng Đỏ đất (`#C84B31`, tối đa `<= 5%` diện tích khung & `<= 25%` số shot đồ họa) cho đúng 1 điểm cảnh báo/sụt giảm thực sự. Khi dùng `tactical_graphics.py` (`dossier_profile`, `flow_chain`, `spec_counter`), luôn truyền tường minh `accent_rgb` thay vì để mặc định màu đỏ đất.

---

## 2. Ánh Xạ 9 Mẫu Sang JSON Cho `script_plan.json` (Mặc Định Lồng Trên Video Thật)

> **Nguyên tắc bất biến:** Không đặt `"synthetic_card": true` cho biểu đồ, số liệu hay thẻ hồ sơ. Mọi shot đồ họa đều gắn `"source_video_path": "<broll_1080p_cung_tap.mp4>"` (kèm `"bg_blur": true` nếu B-roll nền nhiều chi tiết) để `video_builder.py` ghép lớp RGBA (`[vbase][1:v]overlay=0:0:shortest=1`) ngay trên cảnh quay thật.

### A. Số Liệu Hero & Thẻ Tư Liệu (`tactical_graphics.py`)
- Gắn `source_video_path` thật + `kinetic_overlay` (không dùng `synthetic_card: true`):
  - **`spec_counter`** (chốt 1 con số lớn): bắt buộc có `label`, `target_value`, `decimals`, `prefix`, `suffix`, `sublabel`, và **`kicker` bản địa hóa** (tránh fallback tiếng Việt!).
  - **`dossier_highlight`** (`"style": "article_zoom"` hoặc `"dossier"`): **LUÔN truyền tường minh `"kicker"`** bằng ngôn ngữ đích (`ja` / `vi` / `pl`) để không rơi vào giá trị mặc định tiếng Việt trong `tactical_graphics.py`.
  - **`dossier_profile`**: hỗ trợ `"image_path"` thật (ảnh tách từ tập hiện tại, **phải qua `project_isolation.py` cùng tập**), `"name"`, `"role"`, `"thesis"`, đặt `"dim_backdrop": true` để làm dịu nhẹ video chuyển động phía sau.

### B. Ma Trận 2 Cột / Split So Sánh
- Dùng **`tactical_graphics.py` `"mode": "versus_split"`** lồng trực tiếp trên `source_video_path` (bật `"bg_blur": true`) với đủ trường chuẩn:
  - `left_tag`, `left_val`, `left_decimals`, `left_prefix`, `left_suffix`, `left_sub`
  - `right_tag`, `right_val`, `right_decimals`, `right_prefix`, `right_suffix`, `right_sub`
- *(Tránh lạm dụng `remotion` full-canvas nền đặc trừ khi cảnh đó chủ đích là card tách chương ngắn).*

### C. Chuỗi Nhân–Quả (`flow_chain`) & Lưu Ý Chống Tràn Chữ Nhật/Trung/Hàn
- Dùng **`"mode": "flow_chain"`** lồng trên `source_video_path` + `"bg_blur": true` (RGBA tự động phủ lớp tối mờ để video vẫn chuyển động phía sau):
  - Đối với tiếng Nhật (`hokai_keizai_jp`) hoặc tiếng Việt tiêu đề dài, ưu tiên `"layout": "takeaways"` (xếp hàng ngang rộng `1305px`) hoặc giới hạn cột ngang tối đa `12` ký tự tiêu đề / `16` ký tự phụ đề để PIL không tràn dòng vì tiếng Nhật ít dấu cách.

### D. Biểu Đồ Bậc Thang, Thác Số & Donut (`web_graphics.py`)
- Gắn **`source_video_path` thật** (kèm `"bg_blur": true`) + `"kinetic_overlay"` với `"mode"` thuộc Grammar chuẩn (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`) — **tuyệt đối không dùng** các dạng bị `graphics_guard.py` cấm như biểu đồ lưới ô vuông hay đồng hồ kim.
- **BẮT BUỘC đặt `"theme": "transparent_overlay"`** (để `web_graphics.py` bật `omit_background=True`, render thẻ kính tối `#141413` viền vàng `#D8A23A` nổi trên B-roll chuyển động thay vì đứng một mình trên nền đặc) và `"target_market": "<mã_kênh>"` (ví dụ `"ja"`) để tiền tố nguồn tự chuyển thành `"出典: "` (JA) thay vì `"Nguồn: "`.

### E. Bản Đồ Tiến Trình (`map_animator.py`)
- Dùng `"mode": "map_zoom"` với `"theme": "dark_tactical"` (nền tối giống Battlecry 00:10 & 06:34) hoặc `"theme": "editorial_parchment"` (nền giấy bản đồ).
- Khóa cứng theo thị trường:
  - Kênh ngoại (`ja`, `pl`): `"map_standard": "international"`, `"target_market": "ja"`, `"show_vn_islands": false`.
  - Kênh Việt Nam (`vi`): `"show_vn_islands": true` (hiển thị đầy đủ Quần đảo Hoàng Sa & Trường Sa).

### F. Cảnh Báo Rò Rỉ Ngôn Ngữ Trong `doc_templates/renderer.html`
- Các layout `spotlight_dossier` và `question_focus` trong `src/doc_templates/renderer.html` khi nhận ảnh (`panel_image` / `bg_image`) đang in sẵn nhãn tiếng Việt (`TƯ LIỆU THỰC TẾ`, `BỐI CẢNH THỰC TẾ`).
- Vì vậy, đối với kênh tiếng Nhật (`hokai_keizai_jp`) hoặc Ba Lan, **KHÔNG truyền `panel_image` vào 2 layout đó của `doc_layer`** cho đến khi template được đa ngữ hóa; hãy dùng `tactical_graphics.py` (`dossier_profile` / `versus_split` / `flow_chain`) + `web_graphics.py` + `map_animator.py` hoặc Remotion!

---

## 3. Checklist Kiểm Định Khi Ghép Vào `script_plan.json`

1. **Hook 0–30s (`0–15s` sạch hoàn toàn ảnh tĩnh/slide):** mở đầu bằng `2.0–3.5s/shot` B-roll thực tế + tối đa 1 `kinetic_overlay` đếm số hoặc `map_zoom` chuyển động mượt sau giây 15; **0 giây logo intro**.
2. **Tất cả shot `<= 5.5s`:** không tạo bất kỳ shot đồ họa hay B-roll nào dài hơn `5.5s`; chia chuỗi Living Dossier thành các beat `3.0–5.0s` có `spoken_anchor` riêng.
3. **Đồng bộ `strict_overlay_numeric_match`:** mọi chữ số `>= 2` chữ số in trên `spec_counter` / `versus_split` / `bar_chart` / `donut_breakdown` phải xuất hiện tương ứng trong `narration` cùng phân cảnh.
4. **Khoảng thở Telop:** mọi `text_layer_jp` / card caption khi kênh bật `burn_subtitles_long: true` phải giữ khoảng trống đáy `y = 840..1080`.
5. **Cách ly tài nguyên:** mọi `image_path` hoặc `source_video_path` đưa vào thẻ dossier bắt buộc nằm trong chính thư mục `runs/<channel>/<episode_slug>/`.
