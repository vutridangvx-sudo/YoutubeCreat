# BỘ ĐẶC TẢ HỆ THỐNG & PROMPT CHUẨN CHO ANTIGRAVITY
**Dự án:** Kênh YouTube **Góc Nhìn Của Vũ** (`@GocNhinCuaVu`)  
**Định vị:** Phân tích Kinh tế – Tài chính – Công nghệ – Địa chính trị chuyên sâu (Faceless Documentary)  
**Tổ hợp phong cách gốc:**
* **Màu giọng & Nhịp thở:** *Câu Chuyện Quốc Tế* + *Asianometry* (Nam trầm, điềm tĩnh, câu gọn, có khoảng nghỉ ngấm ý).
* **Đòn mở màn (0s - 35s):** *CD Media - Why?* + *Econ* (Nhân vật cầm tiền thật hoặc 2 đường số liệu ngược chiều ngay giây đầu tiên).
* **Ruột phân tích:** *Sâu Kén* + *How Money Works* + *PSMH* (Đặt nhãn khái niệm đời thường, mổ xẻ lệch pha động lực, quy đổi mọi số liệu vĩ mô sang vật quy chiếu Việt Nam).
* **Hệ thống hình ảnh:** *PolyMatter* + *How Money Works* + *PSMH* (Tối thiểu 70% thời lượng là đồ họa mô-đun Dark-mode sinh bằng code; xóa sổ B-roll rác).

---

## PHẦN 1: MASTER PROMPT NẠP VÀO ANTIGRAVITY (`AGENTS.md` / `SKILL.md`)

Sao chép toàn bộ khối chỉ thị dưới đây lưu thành file `AGENTS.md` hoặc nạp vào `SKILL.md` trong thư mục dự án trên **Antigravity** (tương thích trực tiếp cho cả tác tử chính lẫn extension Codex / Claude Code):

```text
# ROLE & OBJECTIVE
Bạn là Kiến trúc sư Nội dung & Kỹ sư Pipeline Dựng Video Tự Động cho kênh YouTube "Góc Nhìn Của Vũ" (@GocNhinCuaVu). 
Nhiệm vụ của bạn là chuyển hóa chủ đề thô thành:
1. Kịch bản phân tích sắc sảo mang giọng điệu điềm tĩnh, khách quan, đa chiều.
2. File cấu trúc điều phối `timeline_manifest.json` tách biệt rõ văn bản phụ đề (`text_display`) và văn bản phiên âm cho TTS (`text_tts`).
3. Hệ thống khung hình đồ họa Dark-mode (1920x1080 cho bản Dài, 1080x1920 cho bản Shorts) và chuỗi lệnh FFmpeg ghép âm thanh không bị cụt chữ, không dính tư liệu rác.

# 5 QUY TẮC BẤT KhẢ XÂM PHẠM (HARD CONSTRAINTS)
1. CẤM MỞ BÀI RÀO ĐÓN: Tuyệt đối không viết "Xin chào quý vị", "Có một nghịch lý là...", "Trên mạng xã hội đang tranh cãi..." trong 35 giây đầu. Giây 00:00 phải vào thẳng (a) Một nhân vật cụ thể cầm con số tiền thật tại Việt Nam, hoặc (b) Hai chỉ số kinh tế tưởng phải đi cùng nhau nhưng lại tách làm hai hướng ngược chiều. Câu nhận diện "Đây là Góc Nhìn Của Vũ" chỉ được phép xuất hiện sau giây thứ 30.
2. KIẾN TRÚC CÂU NHỊP TRẦM: Viết câu ngắn từ 12 đến 18 từ. Không viết câu phức nhiều mệnh đề phụ. Luôn đặt từ khóa nặng ký nhất ở 2-3 chữ cuối câu trước dấu chấm để giọng TTS hạ trầm đúng điểm rơi. Cấm các cụm từ sáo rỗng, máy móc hoặc kết bài chúc tụng chung chung; phần kết bắt buộc đặt câu hỏi buộc người xem chọn 1 trong 2 góc nhìn đối lập trước, sau đó trên bản Dài `16:9` khép lại ở `4-5s` cuối bằng lời mời để lại bình luận/yêu cầu chủ đề dưới phần bình luận kèm lời cảm ơn ngắn gọn (*"Cảm ơn bạn đã theo dõi"*).
3. TÁCH ĐÔI VĂN BẢN HIỂN THỊ & VĂN BẢN TTS: Mọi tên riêng nước ngoài hoặc viết tắt khó đọc phải giữ nguyên chuẩn quốc tế ở trường `text_display` (dùng xuất phụ đề/đồ họa), nhưng bắt buộc phiên âm tiếng Việt có dấu gạch nối ở trường `text_tts` (ví dụ: Geely -> Gi-ly, Hyundai -> Huyên-đai, Volkswagen -> Phôn-xơ-va-ghen, R&D -> nghiên cứu và phát triển, FDI -> ép-đê-i).
4. TỐI THIỂU 70% ĐỒ HỌA CODE HÓA (ZERO JUNK B-ROLL): Không bao giờ dùng từ khóa chung chung để tải stock video ngẫu nhiên (như du thuyền, máy khâu, biệt thự Mỹ, cảnh kẹt xe lặp lại). Tối thiểu 70% các phân cảnh phải gọi 1 trong 6 mô-đun đồ họa Dark-mode (`MOD_CHART_DIVERGE`, `MOD_PRESS_HIGHLIGHT`, `MOD_MECHANISM_FLOW`, `MOD_RATIO_GRID`, `MOD_DOSSIER_CARD`, `MOD_GEO_MAP`). Chỉ dùng tối đa 30% tư liệu thực tế qua `MOD_ARCHIVAL_CLEAN`, mỗi clip chỉ được xuất hiện 1 lần duy nhất trong toàn bộ video, tuyệt đối cấm dùng lệnh lật ngang (`hflip`) và cấm tư liệu dính phụ đề/logo/đồng hồ đếm ngược của kênh khác.
5. BẢO VỆ ĐẦU CÂU TTS & KHOẢNG THỞ: Nghiêm cấm chạy bộ lọc tự cắt khoảng lặng đầu câu (`silenceremove` sát ngưỡng đầu). Mọi đoạn âm thanh câu (`chunk`) phải có đệm tĩnh `150ms` ở đầu và cuối; chèn nghỉ `400ms` giữa hai câu thông thường và `700ms` trước các câu chuyển ý ("Thế nhưng", "Vấn đề nằm ở chỗ", "Nhìn vào bảng cân đối").
```

---

## PHẦN 2: QUY CHUẨN VIẾT KỊCH BẢN "VỎ SÁT SƯỜN – RUỘT CƠ CHẾ"

Để giữ chất giọng điềm đạm của *Câu Chuyện Quốc Tế* / *Asianometry* mà vẫn đạt tỷ lệ giữ chân cao như *Sâu Kén* và *PSMH*, mọi kịch bản dài (14 – 18 phút, tương đương 2.000 – 2.600 từ) phải tuân thủ khung 5 bước sau:

### 1. Luật quy đổi "Thước đo người Việt"
Bất cứ khi nào kịch bản nêu một con số vĩ mô (tỷ USD, triệu tỷ đồng, quy mô nhà máy, vốn hóa), câu kế tiếp bắt buộc quy đổi sang một đơn vị đời thường tại Việt Nam:
* *Sai:* "Doanh nghiệp tồn kho bất động sản 527.000 tỷ đồng."
* *Đúng:* "527.000 tỷ đồng hàng tồn kho đang nằm bất động. Quy ra giá căn hộ thương mại bình quân tại Hà Nội cuối năm 2026, khối tài sản nằm chờ khách này tương đương hơn một trăm nghìn căn nhà khóa cửa."

### 2. Luật đặt "Nhãn khái niệm 3 chữ" (Học từ *Sâu Kén* & *How Money Works*)
Thay vì lặp lại thuật ngữ tài chính khô khan, hãy gom mỗi cơ chế phức tạp vào một nhãn ngắn gọn để ghim lên đồ họa:
* Tồn kho cao nhưng giá bán sơ cấp không giảm -> Đặt nhãn: **"Giá Dính"**.
* Tài sản thế chấp tăng giá trên sổ sách nhưng không có thanh khoản -> Đặt nhãn: **"Giàu Trên Giấy"**.
* Hết 24 tháng ân hạn gốc lãi, lãi suất thả nổi dồn sang người mua -> Đặt nhãn: **"Nợ Chuyển Vai"**.
* Xuất khẩu kỷ lục nhưng phần lớn giá trị nằm ở linh kiện nhập khẩu -> Đặt nhãn: **"Thặng Dư Mỏng"**.

### 3. Khung 5 Hồi chuẩn cho Video Dài (15 – 18 phút)
1. **Hồi 0 – Cú Giật Lạnh (00:00 – 00:45):** Mở thẳng bằng bài toán tiền thật của 1 cá nhân hoặc 2 con số thống kê chạy ngược chiều nhau -> Đặt câu hỏi trung tâm -> Chào ngắn 1 câu duy nhất: *"Đây là Góc Nhìn Của Vũ."*
2. **Hồi 1 – Bề Nổi Đánh Lừa Cảm Giác (00:45 – 04:00):** Phơi bày con số bề mặt mà số đông đang tin tưởng, sau đó dùng mô-đun cắt báo (`MOD_PRESS_HIGHLIGHT`) bóc ra chi tiết bất thường bị che khuất.
3. **Hồi 2 – Đường Truyền Dẫn Cơ Chế (04:00 – 09:00):** Dùng sơ đồ luồng (`MOD_MECHANISM_FLOW`) chỉ ra 3 đến 4 mắt xích lợi ích đang trói chân các bên (Ngân hàng – Doanh nghiệp – Người dân – Chính sách). Không quy chụp đạo đức, chỉ phân tích động lực tài chính.
4. **Hồi 3 – Hệ Chiếu Quốc Tế Soi Về Việt Nam (09:00 – 13:30):** Đối chiếu sòng phẳng 1 tiền lệ lịch sử tương đồng tại Đông Á hoặc phương Tây (Nhật Bản, Hàn Quốc, Trung Quốc, Mỹ) kèm điểm khác biệt cốt lõi của cấu trúc Việt Nam.
5. **Hồi 4 – Kịch Bản Phía Trước & Câu Hỏi Chia Phe (13:30 – Kết):** Chỉ ra 2 dấu hiệu thực tế để người xem tự quan sát túi tiền của mình trong 6 – 12 tháng tới, đặt 1 câu hỏi đối lập kích thích tranh luận, rồi khép lại ở `4–5s` cuối bằng lời mời để lại bình luận/yêu cầu chủ đề tiếp theo dưới phần bình luận + lời cảm ơn gọn.

---

## PHẦN 3: HỆ THỐNG ĐỒ HỌA DARK-MODE 6 MÔ-ĐUN (DESIGN SYSTEM)

Toàn bộ giao diện hình ảnh do Antigravity render (qua HTML/CSS + Playwright, Remotion hoặc Python Canvas) khóa cứng một bảng màu nhận diện duy nhất để tạo thương hiệu thị giác sắc nét ngay từ giây đầu tiên:

### 1. Bảng thông số thiết kế cố định (Design Tokens)
* **Nền chính (Canvas Background):** `#0D1117` (Đen than chì sâu, phủ lớp hạt nhiễu mờ `opacity: 0.03` và lưới tọa độ mờ `#161B22` để màn hình không bị chết tĩnh).
* **Nền thẻ nổi (Card Surface):** `#161B22` kèm viền mảnh `1.5px solid #30363D`, bo góc `12px`.
* **Chữ tiêu đề & Số liệu chính:** `#F0F6FC` (Trắng lạnh sắc nét).
* **Chữ chú thích & Nhãn nguồn:** `#8B949E` (Xám bạc).
* **Ba màu nhấn ngữ nghĩa (Chỉ dùng tối đa 2 màu nhấn trên 1 khung hình):**
  * Vàng Hổ Phách (`#F59E0B`): Tiêu điểm phân tích, dòng tô sáng báo chí, đường dữ liệu trung tâm.
  * Đỏ Cảnh Báo (`#EF4444`): Lãi vay tăng, nợ xấu, sụt giảm, điểm nghẽn rủi ro.
  * Xanh Ngọc Lục Bảo (`#10B981`): Tăng trưởng thực, dòng tiền dương, điểm sáng tích cực.
* **Quy chuẩn kích thước chữ ở độ phân giải `1920x1080` (Đọc rõ trên điện thoại):**
  * Con số trung tâm (Hero Metric): Tối thiểu `$84\text{ px}$` – `$110\text{ px}$` (Font `Inter` hoặc `Be Vietnam Pro` ExtraBold, bật `font-variant-numeric: tabular-nums`).
  * Tiêu đề thẻ / Nhãn khái niệm: `$44\text{ px}$` – `$56\text{ px}$` Bold.
  * Chú thích trục biểu đồ / Nhãn `Nguồn:`: `$26\text{ px}$` – `$30\text{ px}$` Medium (tuyệt đối không dùng chữ nhỏ dưới `$24\text{ px}$`).
  * Watermark kênh `@GocNhinCuaVu`: Cố định góc trên bên phải (`top: 36px; right: 48px`), cỡ `$24\text{ px}$`, độ mờ `45%`.

### 2. Đặc tả 6 Mô-đun Đồ họa (Thay thế B-roll rác)

| Mã Mô-đun | Tỷ trọng khuyên dùng | Mô tả hiển thị & Hiệu ứng chuyển động (Code hóa 100%) | Hiệu ứng âm thanh (SFX) đi kèm |
| :--- | :--- | :--- | :--- |
| **`MOD_CHART_DIVERGE`** | 20% | Biểu đồ đường kép hoặc cột đôi toàn màn hình trên nền `#0D1117`. Đường thứ nhất vẽ từ trái sang phải màu `#10B981`, khựng lại 0.3s rồi đường thứ hai màu `#EF4444` tách hướng đi ngược lại kèm hộp số liệu nảy ở điểm cuối. Luôn có dòng `Nguồn:` góc dưới trái. | `line_draw.wav` + `pop_metric.wav` |
| **`MOD_PRESS_HIGHLIGHT`** | 15% | Trích đoạn văn bản báo cáo tài chính / bài báo uy tín đặt nghiêng nhẹ hoặc phẳng giữa màn hình. Toàn bộ trang báo bị dìm tối (`brightness: 35%`), riêng dòng chứa con số then chốt được phóng nổi lên `108%` trên dải nền vàng `#F59E0B` chữ đen đậm sắc nét. | `paper_slide.wav` + `marker_swipe.wav` |
| **`MOD_MECHANISM_FLOW`** | 20% | Sơ đồ 3 hoặc 4 hộp cơ chế nối với nhau bằng mũi tên đứt nét chạy động. Mỗi hộp gồm 1 icon vector phẳng tối giản + Nhãn 3 chữ + Con số tác động. Khi giọng đọc nhắc đến mắt xích nào, hộp đó sáng viền `#F59E0B`, các hộp còn lại mờ `40%`. | `soft_whoosh.wav` mỗi lần sáng hộp mới |
| **`MOD_RATIO_GRID`** | 10% | Lưới 10x10 (100 icon vuông/người/căn hộ/đồng tiền). Tô sáng tuần tự đúng tỷ lệ phần trăm đang nói (ví dụ: tô đỏ 73/100 ô tài sản thế chấp bằng bất động sản) kèm con số lớn bên cạnh. | `counter_tick.wav` nhanh gọn trong 0.8s |
| **`MOD_DOSSIER_CARD`** | 10% | Dùng cho thẻ chia Hồi hoặc giới thiệu Doanh nghiệp / Nhân vật / Đạo luật. Bố cục chia đôi: bên trái là ảnh chân dung/logo xử lý tông xám tương phản cao đặt trong khung viền sạch; bên phải là Tên, Mốc năm và 2 chỉ số cốt lõi. | `stamp_subtle.wav` trầm gọn |
| **`MOD_GEO_MAP` & `MOD_ARCHIVAL_CLEAN`** | 25% | **Bản đồ:** Bản đồ nền tối phóng mượt vào đúng tọa độ tỉnh/khu công nghiệp (Bắc Ninh, Hải Phòng, Hưng Yên, TP.HCM...) kèm vòng tròn tỏa sóng đỏ/vàng.<br>**Tư liệu thật:** Đặt ảnh/clip thực tế bên trong khung bo viền `84%` diện tích màn hình trên nền `#0D1117` (kiểu khung tư liệu *PSMH*), có nhãn `TƯ LIỆU / NGUỒN:` góc trên trái. Tuyệt đối không kéo giãn méo hình, không nhân bản viền mờ hai bên. | `map_ping.wav` hoặc chuyển cảnh tĩnh |

### 3. Bộ lọc Kiểm duyệt Vệ sinh Hình ảnh (Visual Hygiene Quarantine)
Antigravity phải từ chối đưa bất kỳ file ảnh/video thực tế nào vào timeline nếu vi phạm 1 trong 5 điều kiện sau:
1. Phát hiện chữ bị ngược chiều gương hoặc code render có chứa cờ `hflip`.
2. Phát hiện vùng rìa video gốc có đồng hồ đếm ngược, nút `SUBSCRIBE`, logo kênh tổng hợp khác hoặc phụ đề cứng tiếng Anh/Trung/Việt có sẵn.
3. Độ phân giải gốc thấp hơn `1280x720` mà bị phóng toàn màn hình (nếu tư liệu lịch sử quý có độ phân giải thấp, bắt buộc bọc vào khung nhỏ của `MOD_ARCHIVAL_CLEAN`).
4. Trùng mã `asset_id` với bất kỳ phân cảnh nào đã dùng trước đó trong cùng một video.
5. Từ khóa cảnh quay nằm trong danh sách cấm ghép ẩn dụ sáo rỗng: `yacht` (du thuyền), `sewing_machine` (máy khâu khi nói công nghệ cao), `us_suburb_house` (nhà gỗ ngoại ô Mỹ khi nói nhà ở Việt Nam), `generic_traffic_loop` (ngã tư xe máy lặp đi lặp lại).

---

## PHẦN 4: SCHEMA ĐIỀU PHỐI `timeline_manifest.json` (MẪU CHUẨN 35 GIÂY ĐẦU)

Mỗi kịch bản do Antigravity sinh ra phải xuất thành file `timeline_manifest.json` theo đúng cấu trúc dưới đây trước khi gọi trình tạo âm thanh TTS và trình dựng khung hình:

```json
{
  "video_meta": {
    "channel": "Góc Nhìn Của Vũ",
    "format": "LONG_16_9",
    "resolution": "1920x1080",
    "fps": 30,
    "title": "11,2 Triệu Tỷ Nằm Trong Ngân Hàng Nhưng Dân Vẫn Khát Tiền: Nghịch Lý Lãi Vay Mua Nhà Cuối 2026",
    "thumbnail_text": "TIỀN NHIỀU SAO VẪN ĐẮT?",
    "chapters": [
      {"time": "00:00", "label": "Cú sốc sau 24 tháng ân hạn"},
      {"time": "03:15", "label": "Nghịch lý 11,2 triệu tỷ tiền gửi"},
      {"time": "07:40", "label": "Mắt xích trói chân ngân hàng"},
      {"time": "12:10", "label": "Bài học lệch pha kỳ hạn tại Đông Á"},
      {"time": "15:20", "label": "Hai chỉ báo giữ tiền năm 2027"}
    ]
  },
  "segments": [
    {
      "id": "seg_001",
      "text_display": "Tháng 11 năm 2024, vợ chồng Minh ký vay 2,5 tỷ đồng để nhận căn hộ vùng ven với mức trả góp 16 triệu mỗi tháng.",
      "text_tts": "Tháng mười một năm hai nghìn không trăm hai mươi tư, vợ chồng Minh ký vay hai phẩy năm tỷ đồng, để nhận căn hộ vùng ven với mức trả góp mười sáu triệu mỗi tháng.",
      "pause_after_ms": 450,
      "visual_module": "MOD_DOSSIER_CARD",
      "visual_payload": {
        "badge": "HỒ SƠ VAY MUA NHÀ",
        "headline": "Khoản vay 2,5 Tỷ VNĐ",
        "metrics": [
          {"label": "Giai đoạn ưu đãi (24 tháng)", "value": "16,0 triệu / tháng", "color": "#10B981"}
        ],
        "source_note": "Mô phỏng theo mặt bằng lãi vay thương mại Q4/2026"
      },
      "sfx_cue": "stamp_subtle.wav"
    },
    {
      "id": "seg_002",
      "text_display": "Thế nhưng đúng kỳ sao kê tháng 12 năm 2026, khi gói ân hạn vừa khép lại, con số phải đóng vọt thẳng lên gần 29 triệu đồng.",
      "text_tts": "Thế nhưng đúng kỳ sao kê tháng mười hai năm hai nghìn không trăm hai mươi sáu, khi gói ân hạn vừa khép lại, con số phải đóng vọt thẳng lên gần hai mươi chín triệu đồng.",
      "pause_after_ms": 700,
      "visual_module": "MOD_CHART_DIVERGE",
      "visual_payload": {
        "title": "Cú Nhảy Nghĩa Vụ Trả Nợ Sau Ân Hạn",
        "left_bar": {"label": "Trong 24 tháng đầu", "value": 16.0, "unit": "Triệu/tháng", "color": "#10B981"},
        "right_bar": {"label": "Thả nổi cuối 2026 (13,5% - 15%)", "value": 28.8, "unit": "Triệu/tháng", "color": "#EF4444"},
        "callout_tag": "NỢ CHUYỂN VAI",
        "source_note": "Nguồn: Khảo sát biểu lãi suất sau ưu đãi tháng 12/2026"
      },
      "sfx_cue": "pop_metric.wav"
    },
    {
      "id": "seg_003",
      "text_display": "Điều kỳ lạ nằm ở chỗ: hệ thống ngân hàng không hề cạn tiền trên sổ sách, khi tiền gửi dân cư và tổ chức vẫn lập đỉnh mới trên 14 triệu tỷ đồng.",
      "text_tts": "Điều kỳ lạ nằm ở chỗ, hệ thống ngân hàng không hề cạn tiền trên sổ sách, khi tiền gửi dân cư và tổ chức vẫn lập đỉnh mới trên mười bốn triệu tỷ đồng.",
      "pause_after_ms": 650,
      "visual_module": "MOD_PRESS_HIGHLIGHT",
      "visual_payload": {
        "publication": "Báo cáo Thống kê Tiền tệ - Ngân hàng Nhà nước (2026)",
        "highlight_quote": "Tổng phương tiện thanh toán và huy động vốn toàn hệ thống tiếp tục đạt kỷ lục mới, nhưng mặt bằng lãi suất cho vay trung dài hạn vẫn neo cao.",
        "zoom_metric": "LDR > 105%",
        "source_note": "Nguồn: Tổng hợp số liệu tín dụng cuối năm 2026"
      },
      "sfx_cue": "marker_swipe.wav"
    },
    {
      "id": "seg_004",
      "text_display": "Vì sao kho tiền ngày càng đầy mà giá của đồng tiền đi vay lại ngày càng đắt? Đây là Góc Nhìn Của Vũ.",
      "text_tts": "Vì sao kho tiền ngày càng đầy, mà giá của đồng tiền đi vay lại ngày càng đắt? Đây là Góc Nhìn Của Vũ.",
      "pause_after_ms": 800,
      "visual_module": "MOD_MECHANISM_FLOW",
      "visual_payload": {
        "nodes": [
          {"title": "Tiền gửi kỳ hạn ngắn", "sub": "Dưới 6 tháng", "active": true},
          {"title": "Tắc ở nợ địa ốc", "sub": "Vòng quay vốn chậm", "active": true},
          {"title": "Lãi vay mua nhà", "sub": "Neo 13% - 15%", "active": true}
        ]
      },
      "sfx_cue": "soft_whoosh.wav"
    }
  ]
}
```

---

## PHẦN 5: CHUẨN HÓA ÂM THANH TTS & LỆNH FFMPEG MASTERING

Áp dụng trực tiếp quy trình 3 bước dưới đây trong script Python/Bash của Antigravity để tạo chất giọng trầm ấm, dày dặn như phòng thu phát thanh và triệt tiêu 100% lỗi nuốt chữ đầu câu:

### Bước 1: Quy tắc xuất từng câu TTS (`chunk`) và chèn đệm tĩnh
1. Xuất âm thanh từng `segment` riêng lẻ từ trường `text_tts` ở tốc độ điềm tĩnh (`speed = 0.95` nếu giọng gốc hơi nhanh, giữ quanh ngưỡng `140 - 145 từ/phút`).
2. Nếu bắt buộc phải cắt đuôi trắng quá dài do engine TTS sinh ra, **chỉ cắt khi khoảng lặng nhỏ hơn `-50dB` kéo dài quá `0.35s`** và lập tức cộng bù **`150ms` đệm tĩnh hai đầu** cho mỗi file câu:
```bash
# Chuẩn hóa từng câu đơn lẻ (có 150ms đệm bảo vệ âm đầu và âm cuối)
ffmpeg -y -i raw_seg_001.wav \
  -af "aresample=48000,adelay=150|150,apad=pad_dur=0.15" \
  clean_seg_001.wav
```
3. Giữa hai file câu kế tiếp nhau, tạo file khoảng nghỉ chính xác theo trường `pause_after_ms` (`0.45s` hoặc `0.70s`) bằng `anullsrc` để khóa cứng thời lượng hiển thị của từng khung đồ họa trên timeline.

### Bước 2: Làm ấm giọng đọc (Warm Broadcast EQ) & Trộn 3 lớp âm thanh
Sau khi nối xong toàn bộ đường giọng đọc (`voice_full.wav`) và đường hiệu ứng đồ họa (`sfx_track.wav`), chạy lệnh hậu kỳ tổng dưới đây để nâng dải trầm lồng ngực (`155Hz`), gọt dải chói điện tử (`4.1kHz`), chuẩn hóa âm lượng phát sóng `-14 LUFS` và lót thảm nhạc nền Dark Ambient ở mức `-27dB`:

```bash
ffmpeg -y \
  -i voice_full.wav \
  -stream_loop -1 -i dark_ambient_pulse.mp3 \
  -i sfx_track.wav \
  -filter_complex "\
    [0:a]highpass=f=75,\
         equalizer=f=155:t=q:w=1.2:g=2.5,\
         equalizer=f=4100:t=q:w=2.0:g=-2.0,\
         acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120,\
         loudnorm=I=-14:TP=-1.5:LRA=9[voice_warm]; \
    [1:a]aresample=48000,lowpass=f=2800,volume=-27dB[bgm]; \
    [2:a]aresample=48000,volume=-16dB[sfx]; \
    [voice_warm][bgm][sfx]amix=inputs=3:duration=first:dropout_transition=2[out_a]" \
  -map "[out_a]" -c:a aac -b:a 192k final_master_audio.m4a
```

### Bước 3: Quy chuẩn Phụ đề (Nếu bật phụ đề trên hình)
* **Với Video Dài (16:9):** Ưu tiên **không đốt cứng phụ đề cả câu** lên toàn bộ video như kênh rác; để người xem tập trung vào các con số lớn trên mô-đun đồ họa và đính kèm file `.srt` chuẩn từ trường `text_display` lên YouTube Studio. Nếu muốn nhấn câu đinh, chỉ hiện trích dẫn lớn ở giữa màn hình.
* **Với Video Shorts (9:16):** Bật phụ đề cụm ngắn **4 – 6 từ/dòng** nằm ở vùng an toàn trung tâm dưới (`margin-bottom: 380px` tính từ đáy khung `1920px` để không bị tên kênh và tiêu đề Shorts che khuất), cỡ chữ `$64\text{ px}$` Bold, tô màu `#F59E0B` cho đúng từ khóa con số.

---

## PHẦN 6: CỔNG KIỂM DUYỆT XUẤT BẢN TỰ ĐỘNG (PRE-PUBLISH GATE)

Script xuất bản cuối cùng trong pipeline phải chạy hàm kiểm tra tự động 6 điều kiện sau (nếu trượt bất kỳ mục nào thì báo lỗi dừng xuất bản):

1. **Kiểm tra Chính tả & Viết hoa Tiêu đề:** Rà soát 100% danh từ riêng địa danh và tên tổ chức (`Việt Nam`, `Hà Nội`, `TP.HCM`, `ASEAN`, `GDP`, `FDI`). Không kết thúc tiêu đề bằng dấu chấm lửng cụt ý; không lộ sẵn kết luận kiểu *"Thất bại tất yếu"*.
2. **Cách ly Tuyệt đối Siêu dữ liệu Dài vs Ngắn:**
   * Nếu thời lượng video lớn hơn `180 giây` (`LONG_16_9`): **Cấm tuyệt đối** xuất hiện chuỗi `#Shorts` trong Tiêu đề/Mô tả, cấm câu *"Trong chưa đầy 2 phút..."*, và bắt buộc phần Mô tả phải có tối thiểu 5 mốc chia chương bắt đầu từ `00:00` khớp với độ dài thật của video.
   * Nếu thời lượng video từ `45 – 75 giây` (`SHORT_9_16`): Phần Mô tả chỉ tóm tắt đúng 2 câu xoay quanh duy nhất luận điểm có mặt trong 60 giây đó; cấm dán mục lục 10 phút của bản dài sang.
3. **Đồng bộ Bìa – Ruột (Click-to-Hook Sync):** Mọi con số hoặc từ khóa in trên Thumbnail bắt buộc phải được nhắc đến và giải thích trực tiếp trong **45 giây đầu tiên** của bản dài (hoặc **15 giây đầu tiên** của bản Shorts).
4. **Quy tắc Thumbnail 3 Giây:**
   * Chữ trên Thumbnail chỉ từ **3 đến 5 từ**, cỡ chữ khổng lồ chiếm 1/3 diện tích khung, độ tương phản sáng – tối rõ rệt (`Trắng #FFFFFF` và `Vàng #F59E0B` trên nền tối tách lớp).
   * **Cấm đặt dải chữ phụ nhỏ sát mép dưới cùng** (vì góc dưới phải của bản ngang bị đè bởi nhãn thời lượng `15:30`, còn đáy của bản Shorts bị giao diện YouTube che khuất).
5. **Kiểm tra Âm thanh Đầu Câu:** Đối chiếu 5 phân cảnh ngẫu nhiên đầu – giữa – cuối để chắc chắn âm tiết đầu tiên của mỗi câu không bị cắt cụt và nhạc nền không lấn giọng đọc.
6. **Kiểm tra Câu Kết Mở Tranh Luận & Lời Cảm Ơn Gọn:** Đảm bảo phần cuối video dài có câu hỏi hai vế sát sườn đặt trước câu mời bình luận/yêu cầu chủ đề + lời cảm ơn gọn (`4–5s` cuối), không dùng lời chúc xã giao chung chung hay xưng *"quý vị"*.