# Chuẩn Đa Thị Trường, Archetype & Ngữ Pháp Khớp Hình–Thoại (`shot-visual-director`)

Tài liệu tham chiếu bắt buộc đọc khi phân tích `shot_sheet.json`, đặt truy vấn săn B-roll đa quốc gia, hoặc chấm `Blind 3-Frame QA` (`blind_verify_sheet_*.jpg`).

---

## 1. Khớp Ngữ Cảnh Toàn Tập & Bối Cảnh Quốc Gia (`beat_geography`)

### 1.1 Global-Context First (Bám thế giới thực của toàn tập)
Mọi truy vấn săn B-roll phải neo vào `topic` / `title` / bối cảnh thực của cả tập thay vì dịch máy móc từng từ:
- Tập về **nhà hàng sao Michelin**: *"tấm biển kim loại màu đỏ"* → săn đúng **biển sao Michelin đỏ thực tế** (`MICHELIN Guide plaque`), không lấy ngôi sao 5 cánh; *"điện thoại đặt bàn trên quầy lễ tân"* → cảnh lễ tân nhà hàng đang vận hành, không lấy clip điện thoại bàn trên phông trắng.

### 1.2 Ba chế độ địa lý theo từng nhịp câu (`vi`, `ja`, `pl`, `id`, `de`)
1. **Câu/Tập nội địa theo `target_market` của kênh** (không nêu tên nước khác):
   - **Truy vấn song ngữ bắt buộc:** `1` query bằng ngôn ngữ bản địa (Tiếng Việt / 日本語 / Polski / Bahasa Indonesia / Deutsch) + `1` query tiếng Anh gắn tên nước (`Vietnam` / `Japan` / `Poland` / `Indonesia` / `Germany`). Không gõ query tiếng Anh trần kiểu `"university graduation b-roll"` hay `"factory worker b-roll"`.
   - **Nhân chủng học & biển hiệu theo thị trường:**
     - **`vi` (Việt Nam):** Khi có mặt người, đám đông, trường học, đường phố, biển hiệu → bối cảnh Việt Nam (hoặc Đông Á trung tính không lộ chữ Trung/Hàn/Nhật; cận cảnh bàn tay/máy móc/màn hình code trung tính dùng được). Loại bỏ đám đông phương Tây/Nam Á, lễ phục trường Mỹ, biển quảng cáo ngoại.
     - **`ja` (Nhật Bản — `hokai_keizai_jp`, `map_keizai_jp`, `otonano_tomoshibi_jp`, `doboku_shikumi_jp`):** Bối cảnh/nhân sự/phố xá Nhật Bản (`東京`, `丸の内`, nhà máy Nhật); loại bỏ biển chữ Hán giản thể (Trung Quốc), chữ Hàn hoặc văn phòng cờ Mỹ.
     - **`pl` / `de` (Ba Lan / Đức — `mapa_ekonomii_pl`, `rozsadny_portfel_pl`, `klartext_kasse_de`):** Bối cảnh Trung Âu (`Warszawa`, `Polska`, `Deutschland`), kiến trúc/nhân sự châu Âu; loại bỏ xe buýt vàng Mỹ, tiền USD rải bàn (trừ câu nói về USD), hoặc phố xá châu Á cho chủ đề nội địa Âu.
   - **Prompt sinh ảnh nền (`image-generator`):** Khi có nhân vật con người cho chủ đề nội địa, ghi rõ quốc tịch & bối cảnh (`Vietnamese technician in a Vietnam workshop`, `Japanese salaryman in Tokyo office`, `Polish engineer in a modern Polish plant`).
   - **Đổi trọng tâm địa lý kịch bản:** Khi viết lại từ câu chuyện quốc tế sang nội địa, lọc bỏ toàn bộ clip ngoại cũ khỏi `script_plan.json` và săn nguồn bản địa mới.
2. **Câu nhắc đích danh quốc gia khác** *(vd: kênh `ja`/`pl`/`vi` phân tích `Đức / Germany`, `Mỹ / MIT`, `Trung Quốc`, `Eo biển Malacca`)* → Khớp đúng quốc gia được nêu trong câu thoại đó.
3. **Chủ đề phi địa lý / Vũ trụ / Khoa học thuần túy** *(vd: `kosmos_nauka_pl`, `kosmos_wissen_de` nói về hố đen, thiên hà, NASA/ESA/Hubble, hoặc cận cảnh linh kiện/server rack không người)* → Dùng tư liệu khoa học/kỹ thuật chuẩn quốc tế.

---

## 2. Ma Trận Chất Liệu Theo `production_archetype`

Đọc tỷ lệ từ `compliance_policy.production_archetype` trong `config/channels/<channel_id>.json` (`src/graphics_guard.py`):

| Nhóm / Archetype | Tỷ lệ B-roll thật & Ảnh tĩnh | Quy tắc biểu đồ & Chuyển động |
| :--- | :--- | :--- |
| **`editorial_commentary`** (`goc_nhin_vu`...), **`documentary_broll`**, **`map_motion_doc`** | B-roll quay thật `≥ 50%–75%` (`goc_nhin_vu ≥ 75%`); ảnh tĩnh `≤ 9%–12%`, `max_consecutive_static_shots: 1–2`, `0` ảnh tĩnh trong `0–15s` đầu | Chỉ tách full-frame cho bản đồ `map_zoom`. Mọi biểu đồ dữ liệu (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`, `versus_split`, `spec_counter`, `reticle_stat`) bắt buộc nổi RGBA trên video thật (`"theme": "transparent_overlay"`, `"bg_blur": true` khi nền rối, `3.5–5.5s`); không xuất slide nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`), không vẽ biểu đồ cho 1 con số đơn lẻ |
| **`explainer_motion_2d`**, **`illustrated_storytelling`**, **`audio_first_ambient`** | `min_real_broll_ratio: 0.0–0.25`, `max_static_image_ratio: 0.35–1.0` theo JSON kênh | Giữ khóa `spoken_anchor`, soi `contact_sheet*.jpg`, `camera_motion` / `parallax_move`, và kiểm toán mù 3-frame; mở đầu `0–30s` có chuyển động mượt ấn tượng (`visual awe`) |

---

## 3. Bốn Vai Trò Ngữ Pháp Hình Ảnh (`visual_grammar_role`)

Phân loại từng `beat` trong `shot_sheet.json` theo chuẩn `@PSMH1437` × `@battlecry.khampha`:
1. **`literal_broll`:** Thoại nhắc vật thể/nhân vật/hành động cụ thể → clip quay thật chứa chính vật thể đó (`required_objects`).
2. **`broll_plus_hud` (`video_with_overlay` / `chart_card`):** Thoại nêu 1–2 con số, trích dẫn hoặc so sánh dữ liệu → video thật làm nền + `kinetic_overlay` bán trong suốt (`spec_counter`, `reticle_stat`, `versus_split`, `dossier_highlight`) khớp đúng thời điểm đọc số.
3. **`progressive_map` (`map_zoom`):** Thoại liệt kê chuỗi địa danh/tuyến đường → bản đồ liên tục bật sáng lần lượt từng vùng khớp nhịp đọc (tuân thủ chủ quyền Hoàng Sa & Trường Sa cho `target_market: "vi"`).
4. **`concept_visual` (`archival_photo`):** Ẩn dụ trừu tượng hoặc tư liệu lịch sử sâu (`< 2000`) không có video thật → ảnh sắc nét `≥ 1080px` (0 chữ AI) + `camera_motion` / `parallax_move`.

---

## 4. Danh Mục Lỗi Loại Bỏ Ngay Khi Soi `contact_sheet` & `Blind 3-Frame QA`

Đánh `"verdict": "FAIL"` trong `verify_sheets/blind_qa_verdict.json` nếu dính bất kỳ lỗi nào sau đây:
1. **Lệch nghĩa / Lệch quốc gia (`MARKET: <VI|JA|PL|DE|ID>`):** Vật thể không khớp `Voice` / `required_objects`, niên đại sai, hoặc câu chuyện nội địa nhưng lộ gương mặt/đám đông/biển hiệu lệch quốc gia mục tiêu (không nới lỏng cho *"neutral cooking/walking B-roll"* trên câu thoại tài chính/hợp đồng).
2. **Điểm cắt bẩn ở `MID` hoặc `END`:** Cảnh đầu hợp lệ nhưng giữa/cuối shot nhảy sang cảnh khác (jump-cut qua ranh giới chuyển cảnh gốc), tối đen, hoặc đứng hình (`START | MID | END` bất động).
3. **Chữ rác / Watermark / Crop sâu:** Dính watermark stock, logo, số điện thoại, phụ đề ngoại ngữ cháy sẵn, hoặc crop quá sâu (`crop < 0.78w` hoặc `< 0.75h`) để giấu chữ.
4. **Chất lượng thấp, Vật cản tiền cảnh & Lạm dụng slide/ảnh tĩnh:** Ảnh/video mờ out-of-focus (`is_blurry`), vỡ hạt, nén JPEG nát, `< 1080px`, rung lắc cầm tay (`is_shaky`), ép chậm `speed < 0.75` gây giật khung hình, **quay xuyên qua hàng rào lưới mắt cáo / cột chắn tiền cảnh**, **dính 2 vạch đen viền 4:3 (`pillarbox` / `letterbox`)**, chữ tiêu đề slide bị cắt sát mép trên hoặc đè vùng telop đáy màn hình, dính ảnh tĩnh/slide `chapter_card` nền đặc trong `0–15s` đầu của kênh Video-First, hoặc tách biểu đồ ra slide nền đặc thay vì `transparent_overlay` trên video thật.
