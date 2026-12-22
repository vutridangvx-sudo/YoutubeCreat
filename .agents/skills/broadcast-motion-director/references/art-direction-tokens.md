# Art Direction & Anti-AI-Slop Tokens (`d:\social-video-pipeline`)

Bản đặc tả thẩm mỹ bắt buộc áp dụng trước khi viết code đồ họa cho `remotion/`, `src/editorial_graphics.py`, `src/doc_templates/renderer.html`, `src/web_graphics.py`, và `src/tactical_graphics.py`.

---

## 1. AI-Slop Ban List (Danh sách cấm tuyệt đối)

Loại bỏ ngay các dấu hiệu đặc trưng của đồ họa AI / template SaaS công nghiệp:

- **Nền gradient tối xanh-đen lạnh (`#0D131F → #070A10`, `#0D1117`)** kết hợp lưới tọa độ `64px` mờ kiểu cyber-dashboard.
- **Thẻ glassmorphism bo tròn quá mức & cặp hộp KPI SaaS neon:** Cấm `borderRadius >= 20px`, `rgba(255,255,255,0.04)`, viền neon xanh/đỏ (`#4EFF8E`, `#FF5858`, `#38BDF8`) và cặp 2 hộp KPI tối bằng kích thước nhau không phản ánh tỷ lệ dữ liệu (ví dụ `40%` và `20%` vẽ 2 ô to bằng nhau). Mọi biểu đồ so sánh (`versus_split`, `bar_chart`) **bắt buộc** dùng thanh/cột tỷ lệ thật từ gốc `0` trên nền `tactile_doc_dark` (`#141413`) hoặc `editorial_print` (`#F7F5F0`), góc `0–4px` (tối đa `6px` cho badge chỉ số).
- **Pill badge kèm chấm neon phát sáng** (`boxShadow: 0 0 14px ...`) và mọi hiệu ứng glow/bloom giả trên chữ hoặc thanh biểu đồ.
- **Emoji làm icon** (gây vỡ bảng màu 1-hero-accent và lệch hệ thống thị giác). Chỉ dùng SVG nét đơn (`1.5px–2px` stroke) hoặc icon vector đồng bộ trong `assets/graphics/icons/`.
- **Chuyển động đơn điệu "mùi máy":** `opacity`-only fades, nội suy `linear`, các phần tử bay vào cùng lúc, hoặc hiệu ứng nhấp nhô vô nghĩa (`idle sine-wave wobble / float / glow pulse`) trên nội dung kinh tế – tài chính – thời sự.
- **Tự chế biểu đồ lạ mắt / khó hiểu:** Cấm tuyệt đối lưới ô đánh số / chấm (`waffle / unit_grid / numbered keypad grid` dễ nhầm với tờ lịch, bàn phím hay sơ đồ ghế), biểu đồ 3D nghiêng méo tỷ lệ, biểu đồ radar, hoặc nhồi hơn 3 chuỗi dữ liệu trên một khung hình Short `9:16`.
- **Thanh phụ đề hộp đen chạy nguyên văn ở đáy khung hình:** Gây cảm giác "video AI tự đọc sub" và tranh chấp không gian với đồ họa (luôn ưu tiên khung hình sạch, xuất file `.srt` rời).

### Strict Chart Grammar (Chỉ 4 Dạng Biểu Đồ Chuẩn Kinh Tế)
Mọi biểu đồ phải **đọc hiểu trong dưới 1 giây**, tuyệt đối không tự sáng tạo dạng hình học mới:
1. **Bar Chart (Cột đứng / Thanh ngang gốc 0):** So sánh độ lớn A vs B (ví dụ `500 tỷ vs 38,5 tỷ`).
2. **Donut Chart hoặc 100% Stacked Horizontal Bar:** Thể hiện tỷ trọng / phần trăm trên tổng (ví dụ `4% GDP` trên tổng `100% GDP`).
3. **Line Chart:** Thể hiện biến động theo chuỗi thời gian (`2006 → 2008`) kèm nhãn mốc rõ ràng.
4. **Simple 2-Step Flow / Sankey (`<= 3` nhánh):** Thể hiện dòng tiền hoặc chuyển dịch phân bổ tối giản.

---

## 2. Ba Bảng Màu Chuẩn Biên Tập (Curated Palettes)

Mỗi video chỉ chọn **1 bảng màu chủ đạo** xuyên suốt từ mở đầu đến kết thúc, và tối đa **1 Hero Accent Color** trên cùng một khung hình (không dùng nhiều màu nhấn cạnh tranh nhau).

### Theme A — `editorial_print` (Mặc định cho `goc_nhin_vu`, Kinh tế – Dữ liệu)
Lấy cảm hứng từ *Bloomberg Businessweek × The Economist × Vox*: sáng, có độ tin cậy báo chí, không u ám.

| Vai trò | Token | Mã Hex | Quy tắc sử dụng |
| :--- | :--- | :--- | :--- |
| Paper Ground | `--bg-paper` | `#F7F5F0` | Nền giấy ngà ấm cho biểu đồ, bảng so sánh, trích dẫn |
| Ink Primary | `--ink-primary` | `#181A1C` | Chữ tiêu đề chính, trục số liệu (độ tương phản cao) |
| Deep Navy | `--ink-navy` | `#16263A` | Nền dark-accent tiết chế hoặc tiêu đề phụ trang trọng |
| Data Cobalt | `--accent-cobalt` | `#1D4E89` | Thanh/đường dữ liệu chuẩn, benchmark chính |
| Warm Ochre (Hero) | `--accent-ochre` | `#D4952A` | Con số đắt giá, điểm nhấn chính (tối đa 1 mục/khung) |
| Editorial Teal | `--accent-teal` | `#1F6F64` | Chỉ số tích cực, đối chiếu kỷ luật thị trường |
| Muted Terracotta | `--accent-terracotta` | `#C4493A` | Điểm bùng phát/lạm phát/rủi ro (dùng tiết chế, không tô mảng lớn) |
| Hairline Border | `--rule-hairline` | `#D8D3C8` | Đường kẻ `1px` phân tách khối thay cho khung thẻ bo tròn |

### Theme B — `tactile_doc_dark` (Phóng sự điều tra, Địa chính trị, OSINT)
Tối nhưng **ấm và lì** kiểu phim tài liệu điện ảnh (không dùng xanh tím SaaS).

| Vai trò | Token | Mã Hex | Quy tắc sử dụng |
| :--- | :--- | :--- | :--- |
| Warm Obsidian | `--bg-obsidian` | `#141413` | Nền than ấm; tránh `#000000` thuần hoặc xanh `#0D131F` |
| Charcoal Surface | `--bg-surface` | `#1E1D1B` | Lớp thẻ nâng tối đa 1 bậc, viền `1px solid #32302C` |
| Archival Off-White | `--ink-ivory` | `#EDE9DF` | Chữ chính (mềm mắt hơn `#FFFFFF` gắt) |
| Muted Slate | `--ink-muted` | `#8E8B82` | Kicker, nguồn trích dẫn, nhãn trục phụ |
| Brass Gold (Hero) | `--accent-brass` | `#D8A23A` | Con số tâm điểm, highlight từ khóa |
| Signal Rust | `--accent-rust` | `#C84B31` | Cảnh báo xung đột / biến động mạnh (không dùng cùng lúc với Brass Gold làm 2 hero) |

### Theme C — `archival_dossier` (Hồ sơ lưu trữ, Bối cảnh lịch sử / chính sách)

| Vai trò | Token | Mã Hex | Quy tắc sử dụng |
| :--- | :--- | :--- | :--- |
| Aged Newsprint | `--bg-newsprint` | `#EFECE4` | Nền giấy báo lưu trữ kết hợp grain nhẹ |
| Typewriter Ink | `--ink-type` | `#1E1D1B` | Văn bản hồ sơ, chú thích |
| Highlighter Amber | `--accent-marker` | `#E8C547` | Vệt bút nhớ tô phẳng (flat matte wipe) gạch dưới từ khóa |

---

## 3. Cặp Font Tiếng Việt Cục Bộ (`assets/fonts/` & `remotion/public/fonts/`)

Tuyệt đối không dùng font hệ thống mặc định cho chữ Hero. Luôn nạp đúng font cục bộ có sẵn trong repo:

- **Display / Headline:** `BeVietnamPro` (`700`, `800`, `900`) hoặc `InterTight` (`700`, `800`, `900`).
  - Tracking: `-0.02em` (headline lớn), `-0.01em` (subhead).
  - **Line-height an toàn cho dấu chồng tiếng Việt** (`Ế`, `Ồ`, `Ẩ`, `Ệ`, `Ự`): tối thiểu `1.08–1.18` ở display lớn và `1.28–1.40` ở body. Tuyệt đối kiểm tra không để `overflow: hidden` cắt mất dấu mũ/dấu nặng ở dòng đầu tiên.
- **Body / Supporting Label:** `BeVietnamPro` (`400`, `500`, `600`) hoặc `SpaceGrotesk` (`500`, `600`).
- **Số liệu / Mốc thời gian / Nguồn:** `IBMPlexMono` (`500`, `600`, `700`) kèm `font-variant-numeric: tabular-nums` để số nhảy không bị giật ngang.
- **Quy tắc khoảng cách:** Dùng `px` tường minh cho `gap` và `margin` trong flex/grid quanh chữ lớn — không dùng `em` (vì `em` ăn theo `font-size` cha, dễ gây dính chữ).

---

## 4. Ngăn Xếp 5 Lớp Điện Ảnh (5-Layer Filmic Stack)

Mọi phân cảnh full-canvas (Remotion lẫn HTML/Playwright) phải ghép đủ 5 lớp từ dưới lên trên:

1. **Layer 1 — Tactile Ground:** Nền có độ sâu vật chất (giấy ngà có gradient ánh sáng nhẹ 2–3%, hoặc obsidian lì có radial falloff rất nhẹ). Cấm nền phẳng chết `#000`/`#FFF` hay lưới cyber.
2. **Layer 2 — Real Media / B-Roll:** Video dùng `<OffthreadVideo>` (Remotion), ảnh tĩnh dùng Ken Burns chậm (`scale 1.0 → 1.06` kết hợp pan nhẹ `1–2%`).
3. **Layer 3 — Editorial Graphics & Typography:** Bố cục theo lưới báo chí (`1px` rule lines, khoảng thở rộng, phân cấp rõ *1 Hero + Support*).
4. **Layer 4 — Subtle Color Grade:** Lớp phủ đồng nhất tông màu (`contrast(1.03) saturate(0.95)` hoặc tint ấm nhẹ 3–5%) để đồ họa và B-roll hòa vào cùng một thế giới hình ảnh.
5. **Layer 5 — Optical Film Grain + Soft Vignette:** Monochrome film grain tileable ở `3–5%` opacity (`mix-blend-mode: overlay` hoặc `soft-light`) + vignette viền mềm (`opacity ≤ 0.25`) nằm trên cùng để gắn kết quang học toàn khung hình.

---

## 5. Vùng An Toàn & Nguyên Tắc Khung Hình Sạch (Clean Frame Default)

- **Không đốt cứng thanh phụ đề chạy chữ ở đáy** cho cả `16:9` lẫn `9:16` (`burn_subtitles_long: false`, `burn_subtitles_short: false`). Hệ thống vẫn xuất file `subtitles.srt` riêng để bật phụ đề CC tùy chọn trên YouTube / TikTok / Facebook khi cần.
- Mọi chữ hiển thị trên khung hình đều là **chữ biên tập có chủ đích** (con số đắt giá, nhãn biểu đồ, thẻ nguồn, từ khóa nhấn) đặt hài hòa trên nền B-roll hoặc thẻ báo chí — không lặp nguyên văn từng câu thoại ở đáy.

Khoảng tránh bắt buộc cho chữ nhỏ quan trọng (nguồn dữ liệu, ghi chú pháp lý, nhãn trục nhỏ) để không bị giao diện nền tảng che khuất:
- **`1080×1920` (Shorts / Reels / TikTok):** Tránh `240px` đáy, `140px` đỉnh và `120px` mép phải (nơi đặt nút Like/Comment).
- **`1920×1080` (YouTube 16:9):** Tránh `90px` đáy (nơi đặt thanh tua) và `72px` các mép ngoài.


---

## 6. Tiết Chế Màu Đỏ `75 / 20 / 5` & Cổng Biểu Đồ Nổi Trên Video Thật

1. **Tỷ lệ màu `75 / 20 / 5` cho mọi kênh:**
   - **75% trung tính:** nền giấy/than ấm (`#141413`, `#1E1D1B`, `#F7F5F0`) và chữ chính (`#EDE9DF`, `#152233`).
   - **20% màu nhấn biên tập chủ đạo:** Xanh Cobalt/Navy (`#1D4E89`, `#2E5A88`), Vàng Đồng (`#D8A23A`), Xanh Ngọc/Teal (`#1F6F64`), hoặc Xám Đá (`#767269`). Khi gọi `tactical_graphics.py`, truyền tường minh `accent_rgb` vàng đồng `[216, 162, 58]`, xanh navy `[46, 118, 168]` hoặc xanh ngọc `[52, 168, 134]`.
   - **Tối đa `≤ 5%` diện tích khung hình & `≤ 25%` số shot đồ họa (tối đa 2 shot liên tiếp) dùng Đỏ Đất (`#C84B31` / `#C4493A`, cấm đỏ neon `#FF0000` / `#EF4444`):** chỉ đánh dấu đúng 1 điểm sụt giảm/rủi ro thật sự (1 cột đỉnh rủi ro, 1 dấu X, 1 mũi tên gãy).
2. **Khóa khuôn kênh tài liệu lớn & 1 ý/khung:** Bám bố cục kiểm chứng (*NHK Special*, *Nikkei Visual Data*, *Vox*, *The Economist*, *Bloomberg Originals*): đường kẻ `1–2px`, bo góc `2–6px`, vào gọn `0.3–0.45s` → đứng vững cho mắt đọc → ra gọn.
3. **Chart-vs-Video Meaningfulness Gate & Video-Backed Overlay Only:**
   - Chỉ vẽ biểu đồ khi video thật không tự truyền tải được quan hệ số liệu: so sánh `≥ 2` đại lượng cùng đơn vị gốc `0`, tỷ trọng `100%`, xu hướng `≥ 3` mốc thời gian, hoặc bản đồ địa lý. Với **1 con số đơn lẻ** (vd: *"21 tháng"*, *"lãi vay 20%"*), dùng B-roll quay thật (+ `reticle_stat` / `spec_counter` gọn nếu cần), cấm chế dãy ô vuông/thanh tiến độ trang trí.
   - Trừ bản đồ `map_zoom` và kênh `explainer_motion_2d`, mọi biểu đồ dữ liệu trên kênh Video-First bắt buộc xuất ở dạng nổi RGBA trên B-roll thật (`kinetic_overlay` + `"theme": "transparent_overlay"`, kèm `"bg_blur": true` khi nền rối), không tách riêng thành slide nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`).
