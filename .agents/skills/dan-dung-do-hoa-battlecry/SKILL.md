---
name: dan-dung-do-hoa-battlecry
description: >-
  Cẩm nang đạo diễn dựng hình, nhịp cắt và đồ họa biên tập trích xuất thực chứng từ kênh
  BATTLECRY - KHÁM PHÁ (@battlecry.khampha — _uR4tKh8KIA, lwOfQ_oChu8, RmILUsnRuYc)
  để áp dụng sạch vào các kênh D:\social-video-pipeline (`hokai_keizai_jp`, `goc_nhin_vu`,
  `map_keizai_jp`, v.v.). Dùng khi người dùng nói "dựng kiểu Battlecry", "áp dụng đồ họa Battlecry",
  "phong cách Battlecry", "Living Dossier", hoặc thiết kế `script_plan.json` kết hợp B-roll,
  thẻ hồ sơ Polaroid, ma trận 2 lựa chọn, biểu đồ bậc thang/trừ dần và bản đồ tiến trình.
  KHÔNG dùng cho thu thập kịch bản/SEO (dùng `kichban-battlecry-khampha` / `youtube-packaging-director`)
  và KHÔNG sao chép intro la bàn 8 giây hay logo của kênh gốc.
---

# Đạo Diễn Dựng Hình & Đồ Họa Phong Cách `@battlecry.khampha`

Skill này quy chuẩn hóa **cách dựng video và dùng đồ họa thực chứng** của `BATTLECRY - KHÁM PHÁ` (đo trực tiếp qua 6 bảng liên hoàn 0–40s & 120–360s trên `_uR4tKh8KIA` 190k, `lwOfQ_oChu8` 124k, `RmILUsnRuYc` 202k) và ánh xạ chính xác vào các engine của `D:\social-video-pipeline`.

Chi tiết đầy đủ mẫu hình và JSON chuẩn từng engine nằm trong:
- [`references/battlecry-visual-grammar.md`](references/battlecry-visual-grammar.md) — 9 mẫu đồ họa thực chứng, nhịp cắt từng pha và phối màu.
- [`references/pipeline-engine-mapping.md`](references/pipeline-engine-mapping.md) — Bảng ánh xạ sang `tactical_graphics.py`, `web_graphics.py`, `map_animator.py`, `remotion/` và quy tắc chống rò rỉ ngôn ngữ.

---

## 1. Cấu Trúc Nhịp & 3 Lớp Hình Ảnh Đặc Trưng (Observed Grammar)

Battlecry không dùng một nền tối đơn điệu xuyên suốt mà **đảo chiều nhịp thị giác** giữa 3 lớp rõ rệt:

1. **Lớp A — B-Roll Đời Thực Toàn Màn Hình (`2.0–4.5s/shot`, `8–10.7 cuts/min`):**
   - Dùng ở **Hook mở màn**, các đoạn kể chuyện con người/nhà máy/đường phố, và phần giải pháp.
   - B-roll chọn cảnh có chuyển động thật rõ ràng; có thể kẹp 1 thanh tiêu đề tối gọn đặt ở phần dưới nhưng **trên vùng an toàn phụ đề**.
2. **Lớp B — Bảng Hồ Sơ Sống (*Living Editorial Dossier Canvas*):**
   - Nền giấy/bảng đồng nhất kèm hiệu ứng **lớp lang vật lý (layered Polaroid + thẻ ruy-băng)** và **tiết lộ tuần tự theo từng vế câu nói**: tiêu đề dải màu -> ảnh/video đóng khung viền trắng kèm chân chú thích -> 2–3 thanh bullet -> con số/biểu đồ chốt.
   - Luôn neo **chỉ số vĩ mô bên cạnh ảnh đời sống** (hóa đơn, cửa hàng, dây chuyền, nhân vật).
3. **Lớp C — Bản Đồ Vector Tối Tiến Trình (`Dark Tactical Vector Map`):**
   - Nền biển tối lỳ (`#141D26`–`#1B1E23`), lục địa màu cát nhạt hoặc xám đá, tô sáng **lần lượt từng quốc gia/thành phố** và vẽ đường cung đúng nhịp lời đọc — tuyệt đối không bật hết nhãn ngay từ giây đầu.

---

## 2. 9 Mẫu Đồ Họa Cốt Lõi Của Battlecry

1. **Polaroid Tư Liệu + Số Liệu Khổng Lồ:** 1 khung ảnh viền trắng có bóng đổ bên trái/phải + 1 số liệu cực lớn (`2%`, `+36%`, `12.500`, `>250% GDP`) kèm giải thích 1 dòng (`spec_counter` / `dossier_highlight` / `dossier_profile`).
2. **Biểu Đồ Cột Bậc Thang & Thác Trừ (*Stepped Bar / Waterfall*):** 3–4 cột tăng bậc theo cấp độ đàm phán/chi phí hoặc 1 thanh tổng trừ dần từng khoản chi kẹp ảnh căn phòng/chi tiết (`web_graphics.py` `bar_chart`).
3. **Ma Trận Tiến Thoái Lưỡng Nan 2 Cột (*Dilemma 2-Column Split*):** Chia đôi `"NẾU TĂNG X"` vs `"NẾU GIỮ Y"`, mỗi bên 2 thẻ hậu quả ngắn + 1 biểu đồ/ảnh tiền tệ neo đáy (`versus_split` / `Remotion EditorialVersus`).
4. **Chuỗi Nhân–Quả 2–3 Mắt Xích Có Đường Nối:** Hai thẻ ảnh đối tượng nối bằng đường đứt quãng + 1 dòng luận điểm chốt in đậm ở dưới (`flow_chain` / `doc_renderer` `flow`).
5. **Biểu Đồ Tròn Donut Tối Giản + Video Thực Tế:** Vòng tròn dày 1 tỷ lệ duy nhất bên trái paired 50/50 với khung B-roll đời thực bên phải (`web_graphics.py` `donut_breakdown`).
6. **Bản Đồ Tiến Trình + Thanh Ngang + Ảnh Gài Góc (*Inset Map*):** Bản đồ tối màu, thanh tỷ lệ ngang nhỏ, ảnh tư liệu mini trong khung, bản đồ thế giới thu nhỏ ở góc (`map_zoom` / `doc_renderer` `map`).
7. **Tờ Lịch Mốc Ngày / Thước Thời Gian Nền Lưu Trữ:** Tờ lịch xé ngày/tháng trên nền giấy hoặc 1 đường timeline mảnh có vệt sáng chạy ngang nền video đen trắng mờ (`timeline_bar` / `TimelineMilestone`).
8. **Bộ Ba Khung Ảnh Ngang + Thanh Kết Luận (*Triptych 3-Card*):** 3 khung ảnh song song minh họa 3 mặt hàng/tình huống kèm 1 dải chữ chốt phía dưới (`editorial_graphics.py` / thẻ custom).
9. **Chia Đôi Màn Hình B-Roll 50/50 + Nhãn Giá Cực Lớn:** Hai đoạn footage chạy song song (ví dụ quốc gia A vs B) với dải chữ số to gắn gọn góc dưới (`versus_split` / `split_screen`).

---

## 3. Quy Tắc Chuyển Thể Bắt Buộc Khi Áp Dụng Sang Kênh Nội Bộ (`D:\social-video-pipeline`)

Khi đưa phong cách Battlecry vào **`hokai_keizai_jp`** hoặc bất kỳ kênh nào trong hệ thống, **bắt buộc giữ nguyên 8 hàng rào tuân thủ sau**:

0. **Luật Lồng Đồ Họa Trên Video Thật & Cấm Ảnh Kém Chất Lượng (*Video-Backed Overlay Only*):**
   - **Mọi đồ họa dữ liệu, thẻ hồ sơ và biểu đồ** (`spec_counter`, `versus_split`, `reticle_stat`, `dossier_highlight`, `dossier_profile`, `flow_chain`, `timeline_bar`, `bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`) **chỉ được đặt ở dạng nổi trực tiếp lên B-roll video quay thật có chuyển động (`source_video_path` + `kinetic_overlay`)**. **KHÔNG tách riêng** thành file MP4 biểu đồ nền đặc (`source_gfx_bc_*.mp4`, `editorial_graphics.py` nền kín hay `synthetic_card: true`).
   - Với `web_graphics.py` (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`): luôn đặt **`"theme": "transparent_overlay"`** (thẻ kính tối `#141413` độ trong 94% viền vàng `#D8A23A`, `omit_background=True` để video thật vẫn chuyển động quanh viền).
   - Với các shot nền B-roll nhiều chi tiết/sáng chói: bật **`"bg_blur": true`** trên shot trong `script_plan.json` (`boxblur=16:3, eq=brightness=-0.18:saturation=0.55`) để giữ chuyển động video sống phía sau mà chữ & số vẫn nổi bật tuyệt đối.
   - **Hạn chế tối đa ảnh tĩnh & cấm ảnh kém chất lượng:** Ưu tiên nhúng **clip B-roll động hoặc tư liệu video**; nếu dùng ảnh trong thẻ Polaroid/Dossier, **cấm tuyệt đối** ảnh mờ, vỡ hạt, nén nát hoặc độ phân giải thấp (`< 1080px`).
   - **Ngoại lệ duy nhất được phép toàn khung:** `map_zoom` (bản đồ địa lý có chuyển động zoom/tuyến đường) và `chapter_card` ngắn `1.5–2.0s` (ưu tiên thay luôn `chapter_card` bằng B-roll thật + nhãn chương overlay khi muốn 0 khung đen trơ).

1. **Cắt bỏ hoàn toàn đoạn Intro La Bàn `00:00–00:09` của kênh gốc:**
   - Luật First-30s trong `AGENTS.md` cấm mở đầu bằng chào kênh hoặc logo bumper trong `0–5s`.
   - Phải vào thẳng cảnh thực địa (`2.0–3.5s/shot`) hoặc bản đồ tiến trình khớp ngay Tiêu đề + Thumbnail ở giây `0.00`, và tuyệt đối không đặt ảnh tĩnh hay bảng chữ kín ở `0–15s` đầu đối với kênh Video-First.
2. **Thích ứng bảng màu theo cấu hình kênh (`tactile_doc_dark` vs `editorial_print`):**
   - Kênh gốc Battlecry dùng nền giấy kem ấm `#E4DDD0` cho Bảng Hồ Sơ.
   - Với **kênh dark-mode / khán giả 40–70 tuổi TV như `hokai_keizai_jp`**, **chuyển Bảng Hồ Sơ sang nền `tactile_doc_dark` (`#141413` / `#1E1D1B`, chữ `#EDE9DF`, nhấn `#D8A23A` & `#C84B31`)** để bảo vệ mắt và giữ nhất quán nhận diện, đồng thời giữ nguyên 100% bố cục phân tầng (ảnh khung viền + số lớn + ma trận 2 cột + bản đồ tối). Chỉ dùng nền giấy kem sáng `#E4DDD0` (`editorial_print` / `editorial_light`) nếu kênh hoặc người dùng chọn rõ chế độ sáng.
3. **Chia nhỏ Living Dossier thành các `atomic shots <= 5.5s`:**
   - Trong video gốc `_uR4tKh8KIA`, một bảng dossier dài giữ nguyên phông tới 20–30s (`1.5 cuts/min`), dễ vi phạm giới hạn `max_single_cut_sec` (`5.5s`) của `compliance_guard.py` và làm rơi nhịp giữ chân.
   - Cách giải quyết: tách 1 bảng Battlecry dài thành **chuỗi 2–4 shot ngắn liên hoàn (`3.0–5.0s/shot`)**, hoặc xen kẽ **B-roll toàn cảnh (`2.5–3.5s`) ↔ thẻ Battlecry Dossier (`3.5–5.0s`) ↔ bản đồ (`4.0–5.0s`)** nhằm đạt tỷ lệ B-roll quay thật tối thiểu của kênh (`>= 50%` ở `hokai_keizai_jp`, `<= 45%` đồ họa).
4. **Khoảng trống an toàn cho Telop / Phụ đề (`burn_subtitles_long: true`):**
   - Khác với video gốc tiếng Việt/Anh của Battlecry, các kênh như `hokai_keizai_jp` bật telop chữ Nhật lớn (`Yu Gothic`) dưới đáy. Mọi dải chữ, nguồn và thanh kết luận trên đồ họa **bắt buộc nằm trên mốc `y <= 820px`** (`y = 840..1080` để trống hoàn toàn).
5. **Chống rò rỉ ngôn ngữ & Chủ quyền bản đồ theo thị trường:**
   - Khi chạy trên kênh `ja` / `pl` / `en`: luôn truyền tường minh `"kicker"` và `"target_market"` vào mọi `tactical_graphics.py` / `web_graphics.py` spec để không rơi về chuỗi mặc định tiếng Việt; tránh dùng nhánh ảnh của `doc_templates/renderer.html` (`spotlight_dossier` / `question_focus` khi truyền `panel_image`) trên kênh ngoại trừ phi đã bản địa hóa nhãn, thay bằng `tactical_graphics.py` + `web_graphics.py` + `remotion_renderer.py`.
   - Bản đồ: luôn khóa `map_standard: "international"`, `show_vn_islands: false` trên thị trường nước ngoài (`ja`, `pl`), và giữ nguyên `show_vn_islands: true` (đầy đủ Hoàng Sa & Trường Sa) trên thị trường Việt Nam (`vi`).
6. **Chặn lạm dụng màu đỏ (Tỷ lệ 75 / 20 / 5 — Tiết chế hơn kênh gốc):**
   - Kênh gốc `@battlecry.khampha` dùng nhiều dải đỏ (`#B8292F`) trên tiêu đề và mũi tên; khi áp dụng sang kênh nội bộ, **KHÔNG sao chép mật độ màu đỏ dày đặc đó**.
   - Khóa tỷ lệ **75% trung tính** (`#141413`/`#1E1D1B`/`#EDE9DF` hoặc giấy báo `#F7F5F0`) — **20% màu biên tập điềm tĩnh** (Vàng đồng `#D8A23A`, Xanh Cobalt/Navy `#1D4E89`/`#2E5A88`, Xanh Ngọc `#1F6F64`) — **tối đa `<= 5%` diện tích khung hình & `<= 25%` số shot đồ họa dùng Đỏ Đất (`#C84B31`, cấm đỏ tươi neon)** cho đúng 1 điểm cảnh báo/sụt giảm thực sự.
   - Luôn truyền tường minh `accent_rgb` vàng đồng `[216, 162, 58]` / xanh navy `[46, 118, 168]` / xanh ngọc `[52, 168, 134]` vào `tactical_graphics.py` thay vì để mặc định màu đỏ đất ở mọi cảnh.
7. **Chống đại trà, chống mùi AI & khóa khuôn theo kênh lớn (*Reference-Anchored Restraint*):**
   - Chỉ sử dụng đúng 9 mẫu bố cục thực chứng (học từ *NHK Special*, *Nikkei Visual Data*, *Vox*, *Johnny Harris*, *The Economist*, *BATTLECRY* bản tiết chế); **cấm để AI tự sáng tạo quá đà** (không thêm hộp lồng hộp, không glow/neon, không icon trang trí thừa, không hiệu ứng nhún nhảy đại trà).
   - Mỗi shot đồ họa chỉ mang **1 thông điệp duy nhất** đọc hiểu dưới 1 giây, đường kẻ mảnh `1–2px`, bo góc `2–6px`, vào gọn → đứng vững → ra gọn.
8. **Cấm Biểu Đồ Trang Trí Vô Nghĩa (Single-Metric Chart Ban):**
   - Tuyệt đối không biến 1 con số đơn lẻ không có mốc đối chiếu (như `"21 tháng"`, `"30.000 linh kiện"`, `"lãi 20%"`) thành dãy `N` ô vuông hay thanh tiến độ giống nhau vô nghĩa. Mặc định ưu tiên **video quay thật + `reticle_stat` / `spec_counter` gọn**, chỉ dùng biểu đồ khi thực sự đối chiếu `>= 2` đại lượng cùng đơn vị, tỷ trọng `100%` hoặc chuỗi `>= 3` mốc thời gian theo `broadcast-motion-director`.
