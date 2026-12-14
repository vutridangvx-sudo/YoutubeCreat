# Playbook CTR Cao Đa Thị Trường — Mẫu Thumbnail, Tiêu Đề & Prompt Ảnh Nền

Tài liệu tham chiếu thực chiến cho [`SKILL.md`](../SKILL.md), đúc kết trực tiếp từ kết quả quét hơn 60 Thumbnail đối thủ đầu ngành tại **Việt Nam** (`@battlecry.khampha`, Spiderum, CDTeam Why), **Nhật Bản** (`Paradoxa`, `ReHacQ`, Nikkei/テレ東BIZ), **Ba Lan** (`Good Times Bad Times PL`, `Dla Pieniędzy`, `Astrofaza`) và **Quốc tế** (`RealLifeLore`, `Johnny Harris`, `MagnatesMedia`).

---

## 1. Bản Đồ 11 Studio Template (`src/playwright_thumbnail.py`) Theo Thị Trường & Ngách

| Studio Template | Thị trường / Kênh mặc định | DNA Thị Giác & Lý Do Thắng CTR | Trường bổ trợ tùy chọn (`thumbnail.*`) |
|---|---|---|---|
| **1. `vi_vivid_impact`** | **Việt Nam** (`goc_nhin_vu`, `tech_decode`) | Ảnh rực nét toàn khung (không dìm đen nửa trái!) + nhãn vàng `#FFD43B` + chữ 2 tông màu viền đen dày bóng cứng 3D **không đóng hộp đỏ** + mũi tên xu hướng phát sáng | `trend_arrow: "down" \| "up"`, `focal_xy: [x, y]`, `cutout_image_path`, `secondary_color` |
| **2. `ja_jouhou_bold`** | **Nhật Bản** (`hokai_keizai_jp`, `map_keizai_jp`) | Chữ Nhật **thẳng đứng `0deg`** (`極太ゴシック` — cấm nghiêng kiểu Tây!), thẻ góc `■ 主題`, số vàng kim viền đen kép + **khung đôi đỏ–trắng (`二重枠`)**, giữ sáng 62% bản đồ/hiện trường bên phải | `focal_xy: [x, y]`, `cutout_image_path` |
| **3. `pl_yellow_bar`** | **Ba Lan — Tài chính** (`rozsadny_portfel_pl`) | Cảnh sinh hoạt/tài chính sáng ấm + viền khung vàng + badge đỏ góc trên + chip giá `-1 500 ZŁ` + **thanh băng Vàng Neon `#FFE600` chữ Đen** nổi bần bật ở cỡ `168px` (DNA *Dla Pieniędzy* 589K views) | `focal_xy: [x, y]`, `cutout_image_path` |
| **4. `pl_sticky_map`** | **Ba Lan — Địa kinh tế** (`mapa_ekonomii_pl`) | Bản đồ/địa chính trị sáng toàn khung + **giấy ghi chú vàng dán nghiêng `-3.1deg` (`karteczka`)** đính ghim đỏ + mũi tên cong trắng chỉ thẳng vùng nóng (DNA *Good Times Bad Times PL* 418K views) | `focal_xy: [x, y]` |
| **5. `cosmic_awe_top`** | **Ba Lan — Vũ trụ** (`kosmos_nauka_pl`) | 90% vẻ đẹp vũ trụ JWST/Hubble không bị che khuất + chữ **Trắng & Xanh Tinh Vân `#38BDF8` trải ngang đỉnh bầu trời** + vòng khoanh phóng đại thiên thể (DNA *Astrofaza* 444K views) | `focal_xy: [x, y]`, `accent_color` |
| **6. `black_strip_callout`** | **Quốc tế / Đa năng** (`conflict_osint` & A/B Variant B mọi kênh) | 85% ảnh/bản đồ sáng rõ + **dải băng đen đặc ôm sát từng dòng chữ** góc dưới trái + mũi tên trắng cong chỉ điểm bất thường (DNA *RealLifeLore* 2.1M views) | `focal_xy: [x, y]`, `cutout_image_path` |
| **7. `editorial_dossier`** | Phóng sự hồ sơ / Điều tra (A/B Variant B/C) | Nền giấy lưu trữ sáng `#F2EDE2` bật khỏi Dark Mode YouTube + thẻ ảnh kẹp băng keo xoay `2.1deg` + vòng khoanh & mũi tên mực đỏ vẽ tay `Rough.js` | `focal_xy: [x, y]` |
| **8. `visual_metaphor`** | Ẩn dụ siêu thực / Khoa học (A/B Variant B/C) | Vật thể ẩn dụ chiếm 88% khung hình + chữ nổi 3D viền đen dày **không hộp** để hình ảnh tự kể chuyện | `force_kicker: false` |
| **9. `split_versus`** | Đối đầu Trước–Sau / 2 Quốc gia | Lát cắt xéo `-4deg` + nửa trái xám lạnh vs nửa phải rực màu + huy hiệu mũi tên tròn ở tâm (tự bản địa hóa nhãn `TRƯỚC ĐÂY/HIỆN NAY`, `過去/現在`, `WCZEŚNIEJ/TERAZ`) | `bg_left_image`, `bg_right_image`, `left_label`, `left_metric`, `right_label`, `right_metric` |
| **10. `magazine_poster`** | Poster vĩ mô / Xếp hạng sáng | Phông sáng thoáng + số liệu đỏ cực đại đỉnh khung + ruy-băng xanh đen | — |
| **11. `cinematic_drama`** | Chân dung kịch tính tách lớp | Spotlight ấm + scrim gọn + nhân vật `cutout_image_path` tách nền + tem nghiêng | `cutout_image_path`, `focal_xy` |

---

## 2. Quy Tắc Vàng Khi Viết Prompt Sinh Ảnh Nền (`image-generator`) — Xóa Sổ Ảnh Tối Xám

> **Sai lầm cũ cần loại bỏ:** Không viết *"dark atmospheric negative space on the left 40%, dark rain-slicked night"* cho mọi tập — công thức đó biến nửa trái thành mảng đen chết và làm chìm chủ thể trên màn hình điện thoại.

### Công thức mới theo từng thị trường (`100% zero text` trong ảnh):
1. **Việt Nam (`vi_vivid_impact` — Kinh tế / Công nghệ / Đời sống):**
   - **Ánh sáng & Màu sắc:** `vibrant high-contrast editorial photography, crisp daylight or golden-hour rim lighting, rich color separation (warm amber/red subject against cool teal/slate environment), high clarity at thumbnail scale`.
   - **Bố cục:** Chủ thể chính (nhân vật biểu cảm rõ nét, tòa nhà/cửa hàng, hoặc phép đối lập vật lý như bàn cân, domino, cọc tiền vs hóa đơn) đặt ở **60% bên phải và trung tâm**, phần góc dưới trái có độ sâu trường ảnh mờ nhẹ (`clean shallow-DOF foreground in lower-left corner`) để chữ nổi bật mà cả bức ảnh vẫn sáng rực.
2. **Nhật Bản (`ja_jouhou_bold` — Sụp đổ tổ chức / Bản đồ kinh tế):**
   - Với `hokai_keizai_jp`: Hiện trường nhà máy, trụ sở tài chính hoặc tư liệu lịch sử có ánh sáng tương phản sắc nét ở 60% bên phải, đường nét kiến trúc/công nghiệp rõ ràng ở cỡ nhỏ.
   - Với `map_keizai_jp`: Dùng bản đồ chuẩn quốc tế từ `map_animator.py` (biển xanh sâu `#0A3D6B`, quốc gia tâm điểm tô đỏ tươi `#E61919` viền trắng sáng) hoặc cảnh cảng biển/eo biển nhìn từ trên cao rực sáng.
3. **Ba Lan (`pl_yellow_bar` / `pl_sticky_map` / `cosmic_awe_top`):**
   - `rozsadny_portfel_pl`: Căn hộ Trung Âu ấm sáng rõ chi tiết đời thực (đồng hồ điện, bộ tản nhiệt `kaloryfer`, hóa đơn đặt gần ống kính, biểu cảm chân thực, độ sáng cao).
   - `mapa_ekonomii_pl`: Bản đồ Châu Âu / hành lang thương mại nền sáng tương phản mạnh, chủ thể địa lý nằm ở nửa phải khung hình (`focal_xy` trỏ đúng quốc gia/tuyến đường).
   - `kosmos_nauka_pl`: Thiên thể phát sáng rực rỡ trên nền không gian sâu (hố đen, sao lùn trắng, tinh vân JWST), giữ vùng 28% phía trên gọn để đặt chữ `cosmic_awe_top`.
4. **Hậu tố bắt buộc mọi prompt:** `"strictly zero text, no letters, no numbers, no signage gibberish, no watermarks, no UI overlays"`.

---

## 3. Ma Trận Bổ Trợ Tiêu Đề ↔ Thumbnail Theo Thị Trường

- **Việt Nam (`goc_nhin_vu` — `vi_vivid_impact`):**
  - Thumbnail: Kicker `TẠI SAO?` (pill vàng) + Metric `HƠN 40%` (trắng viền đen 3D) + Headline `ĐÓNG CỬA` (đỏ san hô viền đen 3D, kèm `trend_arrow: "down"`).
  - Tiêu đề: `Vì sao nhiều bếp trưởng xin trả lại sao Michelin ngay sau đỉnh cao?`
- **Nhật Bản (`hokai_keizai_jp` — `ja_jouhou_bold`):**
  - Thumbnail: Tag `■ 欧州EVの罠` + Metric `受注8兆円` (vàng kim viền đen dày) + Khung đôi đỏ `残金7日`.
  - Tiêu đề: `【組織崩壊】なぜ欧州最大のEV電池計画は「受注8兆円」でも破綻したのか？` *(Lưu ý: nếu metric đã ở Thumbnail, đổi Tiêu đề sang góc cơ chế như `【組織崩壊】なぜ欧州期待のEV電池工場は、わずか数年で資金が尽きたのか？` để overlap = 0%)*.
- **Ba Lan Tài chính (`rozsadny_portfel_pl` — `pl_yellow_bar`):**
  - Thumbnail: Badge đỏ `RACHUNKI` + Chip giá `-1 500 ZŁ` + Thanh vàng neon `CICHY POŻERACZ PRĄDU`.
  - Tiêu đề: `Dlaczego rachunki i czynsz rosną, mimo że w domu oszczędzasz?`
- **Ba Lan Vũ trụ (`kosmos_nauka_pl` — `cosmic_awe_top`):**
  - Thumbnail: Kicker `PARADOKS CZASU` + Top Hero `8 MINUT CZY ZERO?`
  - Tiêu đề: `Jak naprawdę wygląda podróż fotonu od Słońca do Twojego oka?`
