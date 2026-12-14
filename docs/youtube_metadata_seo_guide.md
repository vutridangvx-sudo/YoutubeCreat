# Quy Chuẩn Tối Ưu Metadata YouTube (Tiêu Đề, Mô Tả, Tags & Hashtags)

Áp dụng cho **tất cả các kênh** trong `D:\social-video-pipeline` (`goc_nhin_vu`, `tech_decode`, `conflict_osint` và mọi kênh mới), cho cả luồng **Video Dài (`16:9`)** lẫn **YouTube Shorts (`9:16`)**.

---

## 1. Bản Chất Thuật Toán YouTube & Vai Trò Từng Trường Metadata

Thuật toán đề xuất YouTube (Home / Browse / Suggested / Search) ưu tiên **2 nhóm tín hiệu lõi**:
1. **Khả năng hút bấm đúng đối tượng (CTR — Click-Through Rate):** Do bộ đôi **Thumbnail + Tiêu đề** quyết định.
2. **Mức độ giữ chân & hài lòng sau khi bấm (AVD — Average View Duration + Viewer Satisfaction):** Nếu tiêu đề hứa quá đà nhưng nội dung không trả lời ngay ở 30 giây đầu, người xem thoát sớm → thuật toán cắt đề xuất ngay lập tức.

Trong hệ thống hiểu ngữ cảnh (Topic & Entity Understanding) của YouTube:
- **Ưu tiên #1:** Tiêu đề + Thumbnail + **Lời nói thật trong video (Transcript/Audio)** + **2 dòng đầu Mô tả**.
- **Ưu tiên #2:** Mốc thời gian (**Chapters**) và nội dung chi tiết trong Mô tả (giúp YouTube hiểu thực thể, ngữ cảnh và hiển thị Key Moments trên Google Search).
- **Ưu tiên #3 (Phụ trợ):** **Thẻ YouTube (`youtube_tags`)** — theo tài liệu chính thức của YouTube Help, Tags chỉ đóng vai trò nhỏ trong khám phá nội dung, hữu ích nhất cho **từ dễ gõ sai chính tả, bản không dấu tiếng Việt, tên thương hiệu/nhân vật, từ viết tắt và từ đồng nghĩa**.

---

## 2. Quy Chuẩn Chi Tiết Cho Từng Hạng Mục

### A. Tiêu Đề Video (`title_options` — tối thiểu 3 phương án A/B)
- **Giới hạn kỹ thuật YouTube:** Cứng tối đa **100 ký tự** (vượt quá không lưu được).
- **Độ dài tối ưu hiển thị:** **50–65 ký tự** (tối đa nên `<= 70` ký tự để không bị cắt `...` trên điện thoại & giao diện đề xuất).
- **Đặt từ khóa / móc tò mò ở 40 ký tự đầu (Front-loading):** Tên chủ thể chính, nghịch lý hoặc con số đắt giá phải xuất hiện sớm để người lướt mobile đọc trọn ngay trong 1 giây.
- **Bổ trợ — KHÔNG lặp nguyên văn Thumbnail:**
  - *Ví dụ đúng:* Thumbnail ghi `5x20 | 30.000 CHI TIẾT` + `BÀI HỌC XƯƠNG MÁU`, Tiêu đề ghi `Vinaxuki Và VinFast: Vì Sao Một Hãng Được Thương, Một Hãng Bị Soi?`.
  - *Ví dụ sai:* Thumbnail ghi nguyên câu tiêu đề dài 12 từ.
- **3 góc A/B Testing nên có trong `title_options`:**
  1. *Góc Nghịch Lý / Câu Hỏi Gợi Tò Mò* (ưu tiên Browse/Home).
  2. *Góc Bản Chất / Con Số Thực Chứng* (ưu tiên Search + Evergreen).
  3. *Góc Trực Diện / Phản Biện Định Kiến* (kích thích tương tác/bình luận).

### B. Mô Tả Video (`video_description` & `caption`)
- **Giới hạn kỹ thuật YouTube:** Cứng tối đa **5.000 ký tự** (YouTube Data API tính theo byte UTF-8, tiếng Việt có dấu tốn nhiều byte hơn nên giữ gọn khoảng **600–2.200 ký tự** là lý tưởng).
- **Cấu trúc chuẩn 4 tầng cho `video_description` (Video Dài 16:9 & YouTube chuẩn):**
  1. **2 dòng đầu "Above the Fold" (`120–160` ký tự đầu):** Hiển thị trực tiếp ở kết quả tìm kiếm và trước nút *"Thêm / More"* trên điện thoại. Viết tự nhiên như câu dẫn mở màn, **lồng từ khóa chính + tên chủ thể + giá trị cốt lõi người xem nhận được** ngay 2 câu đầu.
  2. **Đoạn bối cảnh (`2–4` câu):** Tóm lược các luận điểm / câu hỏi chính trong video, chèn tự nhiên các thực thể phụ (tên công ty, quốc gia, mốc năm, khái niệm kinh tế/kỹ thuật) trùng khớp với lời thuyết minh.
  3. **Mốc thời gian (`Chapters` — tự động sinh cho video >= 2 phút hoặc khai báo tay trong `chapters`):**
     - Bắt buộc dòng đầu tiên bắt đầu bằng **`00:00`** (hoặc `0:00`).
     - Tối thiểu **3 mốc**, theo thứ tự thời gian tăng dần, mỗi chương dài tối thiểu **10 giây**.
     - Tên từng chương ngắn gọn, chứa từ khóa nội dung thật (giúp Google/YouTube index từng phân đoạn).
  4. **Miễn trừ trách nhiệm (NĐ 147/2024) + 3–5 Hashtags ở cuối cùng.**
- **Với Short (`short_9x16`):** Dùng `caption` ngắn gọn **1–3 câu** chốt nghịch lý + CTA nhẹ (hoặc dẫn xem video dài phân tích đầy đủ trên kênh) + **3–5 hashtags** ở cuối.

### C. Thẻ YouTube (`youtube_tags` — tạo khi cần, khuyến nghị cho mọi tập YouTube)
> **Phân biệt rạch ròi:** `youtube_tags` dán vào ô **"Thẻ (Tags)"** ẩn trong mục *Hiện thêm (Show more)* của YouTube Studio — **KHÔNG** dán vào ô Mô tả!

- **Khi nào cần tạo `youtube_tags`:**
  - Chủ đề có **tên riêng nước ngoài / tên doanh nghiệp / mã kỹ thuật / từ viết tắt** dễ gõ sai chính tả hoặc người Việt hay tìm không dấu (VD: `vinaxuki`, `vinfast`, `byd`, `f35`, `ai`, `bds`, `goc nhin cua vu`).
  - Video mang tính **Evergreen / Searchable** (phân tích kinh tế, công nghệ, lịch sử doanh nghiệp, giải mã khí tài).
  - *Có thể bỏ qua hoặc chỉ giữ 5–8 thẻ tinh gọn* nếu là clip ngẫu hứng thuần Shorts không cần từ khóa phụ trợ; tuyệt đối không nhồi nhét cho đủ 500 ký tự.
- **Quy chuẩn kỹ thuật `youtube_tags`:**
  - **Giới hạn cứng YouTube:** Tổng độ dài **<= 500 ký tự** cho toàn bộ danh sách thẻ (YouTube tính **từng chữ + dấu phẩy ngăn cách + 2 dấu ngoặc kép ngầm** cho mỗi thẻ chứa khoảng trắng). Vì vậy ngân sách an toàn nên giữ **`<= 420–450` ký tự**.
  - **Số lượng tối ưu:** **5–12 thẻ sát chủ đề** (nhóm theo: 1 thẻ thương hiệu kênh + 2–3 cụm khóa chính có dấu + 2–3 biến thể không dấu/dễ gõ sai + 2–4 thực thể/chủ đề liên quan trực tiếp).
  - **Định dạng:** Mảng chuỗi trong `script_plan.json` (`"youtube_tags": ["...", "..."]`), khi xuất ra `post_package.md` sẽ nối bằng dấu phẩy `, ` để copy dán 1 lần vào YouTube Studio.
  - **Không viết `#`** trong `youtube_tags` và **không chứa dấu phẩy `,`** bên trong một thẻ đơn.

### D. Hashtags (`hashtags`)
- **Hiển thị trên YouTube:** YouTube tự chọn tối đa **3 hashtag nổi bật nhất** trong mô tả để hiển thị phía trên tiêu đề video.
- **Giới hạn cứng:** Theo YouTube Help, video có **trên 60 hashtag** sẽ bị **bỏ qua toàn bộ hashtag** (và có nguy cơ bị đánh dấu spam).
- **Khuyến nghị chuẩn pipeline:** **3–5 hashtags** đặt ở **dòng cuối cùng của Mô tả** (`#TenKenh #ChuDeChinh #ThucTheChinh`), viết liền không dấu cách, không ký tự đặc biệt. Không chèn `#hashtag` vào giữa Tiêu đề (trừ khi thực sự cần cho chiến dịch đặc thù).

### E. Danh Mục Video & 5 Thông Số Cài Đặt YouTube Studio (`youtube_category`, `publish_schedule`, `subtitles.srt`, `end_screen`, `info_cards`, `video_quizzes`)
Khi xuất `post_package.md`, `src/video_builder.py` và `src/youtube_metadata.py` tự động kiểm định và trình bày rõ danh mục cần chọn trong *Hiện thêm* cùng đủ 5 hộp chức năng cột phải trang *Chi tiết video* của YouTube Studio:
0. **Danh mục Video (`youtube_category` — mục `Hiện thêm → Danh mục`):**
   - **Kênh Kinh tế, Bình luận, Địa kinh tế, Tài chính gia đình (`goc_nhin_vu`, `hokai_keizai_jp`, `map_keizai_jp`, `mapa_ekonomii_pl`, `rozsadny_portfel_pl`):** Chọn **`Giáo dục` (`Education` / `教育` / `Edukacja` — ID `27`)** → chọn thêm *Loại video Giáo dục*: **`Tổng quan về khái niệm` (`Concept overview`)** hoặc **`Ứng dụng thực tế` (`Real-life application`)**.
     - *Cảnh báo bẫy thuật toán & pháp lý:* **Không chọn `Tin tức và chính trị` (`News & Politics` — ID `25`)** cho video bình luận/phân tích cơ chế vì dễ bị bộ lọc tự động gắn nhãn nhạy cảm (`$ vàng` — Limited Ads) và xung đột ranh giới không mạo danh cơ quan báo chí theo Nghị định 147/2024/NĐ-CP.
   - **Kênh Vũ trụ, Khoa học, Công nghệ, Giải mã kỹ thuật (`kosmos_nauka_pl`, `tech_decode`, `conflict_osint`, `conflict_osint_jp` — hoặc các tập Pillar `cong_nghe_ai` của `goc_nhin_vu`):** Chọn **`Khoa học và công nghệ` (`Science & Technology` / `科学と技術` / `Nauka i technika` — ID `28`)**.
1. **Chế độ hiển thị → Đã lên lịch (`publish_schedule`):**
   - Chọn **`Đã lên lịch (Scheduled)`** trước giờ mở công khai tối thiểu `1–2` tiếng (tắt `Premiere` mặc định) để YouTube xử lý xong chuẩn VP9/HD, quét bản quyền và lập chỉ mục phụ đề.
   - Quy đổi sẵn **khung giờ vàng thị trường đích** sang **giờ Việt Nam (`UTC+7`)**:
     - Thị trường `vi` (`UTC+7`): `19:30–21:00` tối ngày thường hoặc `09:00–10:30` cuối tuần (Shorts: `11:30–13:00` / `18:30–20:00`).
     - Thị trường `ja` (`JST UTC+9`): `19:00–21:30 JST` → cài **`17:00–19:30` giờ VN**.
     - Thị trường `pl` (`CET UTC+1` / `CEST UTC+2`): `18:00–20:30` giờ Ba Lan → cài **`00:00–02:30` sáng giờ VN (`CET`)** / **`23:00–01:30` giờ VN (`CEST`)**; riêng kênh nghe ngủ `kosmos_nauka_pl`: `21:30–23:00` giờ Ba Lan (`03:30–05:00` sáng giờ VN `CET`).
2. **Phụ đề (`subtitles.srt`):**
   - Tải trực tiếp file `subtitles.srt` sạch (`Có mốc thời gian / With timing`) lên mục **Phụ đề** của YouTube Studio — bắt buộc cho các kênh `Clean Frame Default` (`vi`, `pl`) và khuyến nghị cho cả kênh `ja` đã đốt telop để thuật toán YouTube đọc chính xác thực thể & hỗ trợ dịch CC.
3. **Màn hình kết thúc (`end_screen`):**
   - Dành cho Video Dài `16:9` có thời lượng `>= 25s`, đặt trong **`5–20` giây cuối** (chuẩn `12–15s` cuối), gồm tối đa `2–3` phần tử: `Video phù hợp nhất với người xem (Best for viewer)` + `Danh sách phát / Video cùng Pillar` + `Nút Đăng ký`.
   - Với `short_9x16`: không gắn End Screen 16:9 mà gắn **`Video có liên quan (Related video)`** trỏ về tập dài.
4. **Thẻ thông tin chữ `(i)` (`info_cards` — KHÔNG nhầm với `youtube_tags`):**
   - Tối đa `5` thẻ (tối ưu `1–2` thẻ từ giữa đến cuối bài, **tránh đặt trong `00:00–00:45`** để không kéo người xem thoát sớm).
   - Giới hạn cứng của YouTube Studio: **`teaser_text <= 30` ký tự**, **`custom_message <= 30` ký tự**, cấm `<` và `>`.
5. **Câu đố vui (`video_quizzes` — Video Elements Quiz trên Video Dài `16:9`):**
   - Cho phép tối đa `10` câu đố/video (tối ưu **`1–2` câu đố trắc nghiệm** đặt tại mốc cao trào số liệu; tắt mặc định giữa/cuối bài trên kênh nghe ngủ `kosmos_nauka_pl`).
   - Giới hạn cứng YouTube Studio: `2–4` đáp án, mỗi đáp án **`<= 80` ký tự** (khuyến nghị `<= 65` ký tự cho mobile), `1` đáp án đúng (`correct_index`), giải thích đáp án **`<= 500` ký tự**, cấm `<` và `>`.
   - **Lưu ý quan trọng:** YouTube Studio **không cho phép chỉnh sửa chữ Câu đố vui sau khi bấm Lưu** (muốn sửa phải xóa tạo lại) — luôn copy từ mục `3b.5` trong `post_package.md` đã vượt qua `audit_youtube_metadata()`.

---

## 3. Các Điều TUYỆT ĐỐI CẦN TRÁNH (Hard Bans & Bẫy Thuật Toán)

| # | Điều cấm / Bẫy | Hệ quả trên YouTube & Pháp lý | Cách xử lý đúng |
|---|---|---|---|
| **1** | **Dùng dấu ngoặc nhọn `<` hoặc `>`** trong Tiêu đề, Mô tả, Caption, Tags, Hashtags, Chapters (kể cả `->`, `=>`, `>=`, `<=`, `<3`, `<10%`, `>50%`, thẻ HTML `<b>`) | **YouTube Studio báo lỗi ĐỎ và từ chối lưu / upload** (chặn XSS/HTML injection) | Thay bằng mũi tên Unicode **`→`**, ký hiệu toán học **`≥`**, **`≤`**, trái tim **`❤️`** hoặc viết bằng chữ tiếng Việt (*"hơn 50%"*, *"dưới 10%"*, *"từ 2020 trở đi"*) |
| **2** | **Nhồi danh sách tag / từ khóa ngăn cách bằng dấu phẩy vào ô Mô tả** (VD: `Từ khóa: vinfast, xe điện, byd, ô tô, tin hot...`) | Vi phạm chính sách **Spam, Deceptive Practices & Scams** của YouTube → bóp đề xuất hoặc gỡ video | Chỉ viết **câu văn tự nhiên** trong Mô tả; đưa danh sách từ khóa phân tách dấu phẩy vào riêng ô **`youtube_tags`** |
| **3** | **Gắn tên kênh lớn, người nổi tiếng, sự kiện hot không liên quan** vào Tiêu đề / Mô tả / Tags / Hashtags | Vi phạm **Misleading Metadata** → có thể nhận gậy cảnh cáo (Strike) | 100% thực thể trong metadata phải thực sự được nhắc tới trong nội dung video |
| **4** | **Clickbait sai sự thật / hứa hão** (tiêu đề gây sốc nhưng video không trả lời) | Tụt mạnh AVD & Satisfaction → YouTube cắt phân phối hàng loạt | Tạo khoảng trống tò mò dựa trên **nghịch lý thật / số liệu thật** có trong kịch bản và trả lời rõ trong video |
| **5** | **Viết HOA TOÀN BỘ tiêu đề (ALL CAPS)**, spam dấu câu `!!!???`, chèn ký tự markdown lạ (`*`, `_`, `~`, `` ` ``, `{`, `}`) | Bị đánh giá chất lượng thấp/spam, giảm tin cậy trên kênh phân tích | Viết hoa chuẩn đầu câu / Title Case có chừng mực; giữ tối đa 1 cụm ngắn in hoa nếu thật sự nhấn mạnh |
| **6** | **Nhồi quá nhiều Hashtags (`> 10–15` cái)** hoặc nhét hashtag dày đặc lên Tiêu đề | Loãng tín hiệu chủ đề; `> 60` hashtag bị YouTube hủy toàn bộ | Giữ đúng **3–5 hashtags** sát chủ đề ở cuối mô tả |
| **7** | **Lặp nguyên văn tiêu đề lên Thumbnail** hoặc nhồi > 6 từ lên ảnh bìa | Lãng phí 50% diện tích truyền tải thông điệp, giảm CTR trên màn hình điện thoại | Thumbnail chỉ 3–6 từ + 1 con số đắt giá, đóng vai trò **bổ trợ** cho Tiêu đề |
| **8** | **Vi phạm NĐ 147/2024 & Nhắc nền tảng đối thủ** (*Bản tin, Thời sự, Phóng viên, Thông tấn* hoặc *TikTok, CapCut, Douyin*) | Rủi ro pháp lý Việt Nam & giảm đề xuất chéo nền tảng | Dùng ngôn ngữ bình luận/phân tích cá nhân và trung lập nền tảng |

---

## 4. Schema Chuẩn Trong `script_draft.json` / `script_plan.json`

```json
{
  "title_options": [
    "Vinaxuki Và VinFast: Vì Sao Một Hãng Được Thương, Một Hãng Bị Soi?",
    "Thất Bại Của Vinaxuki Và Canh Bạc Hệ Sinh Thái VinFast",
    "Giấc Mơ Ô Tô Việt Giữa Cơn Bão Xe Điện Trung Quốc"
  ],
  "video_description": "Hễ nhắc tới Vinaxuki, nhiều người lại thấy tiếc nuối. Nhưng nhắc tới VinFast, dư luận lập tức chia làm hai phe tranh cãi gay gắt.\n\nTrong video này, tôi đặt cả hai lên bàn cân kinh doanh sòng phẳng: xuất phát điểm chuỗi cung ứng của Vinaxuki, cách VinFast xoay trục sang xe điện trước áp lực từ BYD và xe điện Trung Quốc, cùng động cơ hệ sinh thái phía sau.",
  "caption": "Vì sao nhắc Vinaxuki người ta thương, nhắc VinFast người ta soi? Nhìn sòng phẳng vào bài toán quy mô 30.000 chi tiết và cuộc đua xe điện.",
  "youtube_tags": [
    "Góc Nhìn Của Vũ",
    "goc nhin cua vu",
    "Vinaxuki",
    "VinFast",
    "ô tô Việt Nam",
    "o to viet nam",
    "xe điện Trung Quốc",
    "Vingroup",
    "phân tích kinh doanh"
  ],
  "hashtags": [
    "GocNhinCuaVu",
    "Vinaxuki",
    "VinFast",
    "OToVietNam"
  ],
  "thumbnail": {
    "kicker": "VINAXUKI · VINFAST",
    "highlight_metric": "30.000",
    "headline": "THƯƠNG HAY SOI?"
  },
  "pinned_comment": "Theo bạn, bài học lớn nhất từ Vinaxuki sang VinFast nằm ở nguồn vốn, chuỗi cung ứng hay chiến lược hệ sinh thái?",
  "youtube_category": {
    "category_key": "education",
    "education_type": "concept_overview"
  },
  "publish_schedule": {
    "visibility": "scheduled",
    "premiere": false,
    "target_window_local": "19:30–21:00 (Thứ Ba–Thứ Năm / Chủ Nhật)",
    "vn_time_window": "19:30–21:00 giờ VN (UTC+7)"
  },
  "end_screen": {
    "duration_sec": 15,
    "elements": [
      {"type": "video_best_for_viewer", "note": "Thuật toán tự khớp lịch sử người xem"},
      {"type": "playlist", "target_hint": "Danh sách phát Kinh tế - Kinh doanh"},
      {"type": "subscribe", "note": "Nút Đăng ký kênh"}
    ],
    "verbal_bridge": "Nếu muốn nhìn sâu hơn cách dòng tiền định đoạt chuỗi cung ứng, mời bạn xem tiếp phân tích trên màn hình."
  },
  "info_cards": [
    {
      "time": "04:20",
      "card_type": "video",
      "target_hint": "Tập phân tích chuỗi cung ứng công nghiệp phụ trợ",
      "teaser_text": "Bẫy quy mô 30.000 linh kiện",
      "custom_message": "Xem thêm bài toán quy mô"
    }
  ],
  "video_quizzes": [
    {
      "time": "03:15",
      "question": "Một chiếc ô tô thương mại trung bình cần khoảng bao nhiêu chi tiết linh kiện đồng bộ?",
      "options": [
        "Khoảng 3.000 chi tiết",
        "Khoảng 10.000 chi tiết",
        "Khoảng 30.000 chi tiết",
        "Hơn 100.000 chi tiết"
      ],
      "correct_index": 2,
      "explanation": "Một mẫu xe hơi tiêu chuẩn gồm khoảng 30.000 chi tiết; thiếu sản lượng đủ lớn thì chi phí khuôn dập trên mỗi đầu xe sẽ đội lên rất cao."
    }
  ]
}
```

---

## 5. Kiểm Định Đóng Gói CTR Tự Động (`src/packaging_guard.py`)

Trước khi render, mọi `script_draft.json` / `script_plan.json` được chấm điểm tự động qua `src/packaging_guard.py` (tích hợp trong `src/compliance_guard.py`) theo playbook `.agents/skills/youtube-packaging-director/SKILL.md`:
- **Ngân sách chữ 0,5 giây:** Tổng toàn ảnh bìa tối ưu **3–6 từ** (Latin) / **8–16 ký tự** (CJK), tối đa 2–3 tầng, **không gắn `subline` chữ nhỏ trên 16:9**.
- **Tách vai Tiêu đề ↔ Thumbnail:** Tỷ lệ trùng từ khóa nội dung `< 35%` — Thumbnail giữ con số/kết cục sốc, Tiêu đề đặt câu hỏi *"Vì sao?"* / cơ chế ẩn.
- **Đa dạng A/B:** Độ tương đồng giữa 3 phương án `title_options` phải `< 62%` và tránh mở đầu thụ động (*"Phân tích về..."*, *"Tìm hiểu về..."*).
- **Ngưỡng mục tiêu:** Điểm Packaging CTR **`>= 80/100`** (Grade A/B cao).

---

## 6. Nghiên Cứu Từ Khóa, Giải Phẫu Tiêu Đề Đối Thủ & Lọc Tag An Toàn (`src/youtube_seo_intel.py`)

Công cụ Shared Core `src/youtube_seo_intel.py` (gọi trực tiếp hoặc qua `studio_pipeline.py seo-research`) giúp tìm từ khóa tìm kiếm thật, giải mã cách đặt tiêu đề và SEO on-page của video top đầu cùng chủ đề, đồng thời trích xuất bộ thẻ sạch để dùng ngay:

1. **Nghiên cứu trọn gói theo chủ đề + kênh/video đối thủ (`seo-research`):**
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" seo-research --channel goc_nhin_vu --topic "tại sao vinfast lỗ vẫn mở rộng" --top 8
   ```
   Có thể truyền thêm `--competitor-channels <url...>` (phân tích Winners vs Losers của trang kênh đối thủ), `--competitor-videos <url...>` và `--apply-plan "<path>\script_plan.json"` để nạp trực tiếp `youtube_tags` sạch (đạt chuẩn `audit_youtube_metadata()`).

2. **Các lệnh chuyên biệt trong `src/youtube_seo_intel.py`:**
   - `keywords --seed "<từ khóa>" --channel <id>`: Quét YouTube Autocomplete + mở rộng đuôi câu hỏi (`vì sao`, `phân tích`, `so sánh` / `なぜ`, `仕組み` / `dlaczego`, `jak`).
   - `topic --query "<chủ đề>" --top 8`: Kiểm định top video đang xếp hạng cao, chấm điểm SEO On-Page (0–100), chỉ ra khoảng trống SERP (video top thiếu Chapters từ `00:00`, tiêu đề quá dài > 68 ký tự, bỏ trống Tags).
   - `channel --url <channel_url...>`: Giải phẫu kênh đối thủ (Winners vs Losers) để lấy từ khóa tạo đột phá lượt xem và cấu trúc tiêu đề thắng cuộc.
   - `videos --urls <video_url...>`: Bóc tách chi tiết tags gốc, Chapters, 160 ký tự đầu Mô tả (Above-the-Fold) và hashtags.

3. **Cơ chế lọc Tag 2 lớp (Chống vi phạm Misleading Metadata):**
   - Xuất minh bạch **thẻ gốc từng video top** để tham khảo.
   - Tự động tổng hợp **`recommended_safe_tags`** (`<= 450/500` ký tự): loại bỏ tên kênh/handle đối thủ, nền tảng đối thủ (`tiktok`, `capcut`...), ký tự cấm (`<`, `>`, `,`, `#`), ưu tiên thẻ trùng chủ đề + biến thể không dấu tiếng Việt + tên kênh của mình.
