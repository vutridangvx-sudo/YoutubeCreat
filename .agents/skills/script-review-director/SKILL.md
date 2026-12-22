---
name: script-review-director
description: >-
  Cổng Review Kịch Bản Độc Lập (Independent Script Review Gate) bắt buộc áp dụng cho toàn bộ các kênh tại
  D:\social-video-pipeline (`goc_nhin_vu`, `map_keizai_jp`, `hokai_keizai_jp`, `mapa_ekonomii_pl`,
  `kosmos_nauka_pl`, `tech_decode`, `conflict_osint` và mọi kênh mới). Tự động kích hoạt ngay sau khi
  viết xong bản thảo (`script_draft.json`, `script_plan.json`, `editorial_article.md`, `bilingual_review.md`)
  và TRƯỚC khi trình người dùng duyệt hoặc chuyển sang săn B-roll / render MP4. Giao Subagent `research`
  độc lập phản biện kịch bản theo 5 trục, xuất `script_review_report.md` đạt `Status: PASSED` mới mở khóa.
---

# Script Review Director — Cổng Review Kịch Bản Độc Lập (Mọi Kênh)

Mục tiêu: Ngăn chặn lỗi biên tập, lỗi logic, sai phép tính quy đổi, tụt nhịp retention, lỗi khẩu ngữ TTS và "mùi AI / văn dịch" lọt qua trước khi trình người dùng duyệt hoặc đi vào săn B-roll / dựng MP4.

Cổng kỹ thuật bắt buộc (`require_script_review_before_render: true` trong `config/channels/*.json`):
- `commentary_studio.py audit-draft` (với `goc_nhin_vu`) và `video_builder.py` (với **mọi kênh**) sẽ **chặn cứng** nếu thiếu `script_review_report.md` hoặc trạng thái chưa đạt `Status: PASSED`.

---

## 1. Thời Điểm Kích Hoạt Bắt Buộc

Chạy **ngay sau khi hoàn tất viết bản thảo kịch bản** và **trước**:
- Bước trình người dùng duyệt (`goc_nhin_vu`: trước `audit-draft --strict-exit` và trước khi gửi Vũ đọc).
- Bước bóc shot / săn B-roll (`map_keizai_jp`, `hokai_keizai_jp`, `mapa_ekonomii_pl`, `kosmos_nauka_pl`, `tech_decode`, `conflict_osint`: ngay sau khi chốt `script_draft.json` / `bilingual_review.md`).

---

## 2. Quy Trình 3 Bước Bắt Buộc

### Bước 1 — Giao Subagent `research` Độc Lập Phản Biện Kịch Bản

**Không tự chấm bài của chính mình trong cùng mạch viết.** Gọi `invoke_subagent` với `TypeName: "research"`, `Role: "Independent Script Critic"`, truyền đúng đường dẫn tuyệt đối các file bản thảo của tập:
- Kênh `goc_nhin_vu`: `vu_brief.json`, `editorial_article.md`, `long/script_draft.json`, `short/script_draft.json`.
- Kênh ngoại (`ja`, `pl`, ...): `script_draft.json` (hoặc `script_plan.json`) + `bilingual_review.md`.
- Kênh khác: `script_draft.json` (hoặc `script_plan.json`).

Yêu cầu Subagent chấm điểm (`0–100`) và soi lỗi chi tiết theo **5 Trục Bắt Buộc**:

1. **Logic, Độ Mới Chủ Đề & Khớp Câu Mở Ý (25 điểm):**
   - **Chống trùng chủ đề (Topic Duplication Check):** Đối chiếu chủ đề, chủ thể/sự kiện cốt lõi và góc phân tích của bản thảo với danh sách tập đã đăng / đang làm của kênh (`studio_pipeline.py inventory --channel <id>`). Nếu lặp lại cùng vụ việc/doanh nghiệp/luận điểm mà không có góc tiếp cận mới rõ rệt (hoặc không khai báo `distinct_angle_justification >= 30` ký tự) → gắn lỗi **`Critical`** (`REVISE_REQUIRED`) ngay.
   - Câu mở ý (Topic Sentence) có khớp với dẫn chứng liền sau không? Có nhảy cóc nhân–quả, mâu thuẫn giữa các hồi, hoặc lặp lại cùng 1 luận điểm ở 2 cảnh khác nhau không?
   - **Chống cắt cộc cơ học trên kịch bản Short (`short_9x16`):** Kiểm tra kỹ xem bản Short có bị nén cơ học kiểu gạch đầu dòng khiến mất cầu nối *"vì sao → dẫn tới điều gì"*, nhảy cóc từ số liệu sang kết luận mà bỏ mất cơ chế giải thích, hoặc làm câu nói bị cụt ý không. Theo nguyên tắc `Content-First Duration`, **không ép khung cứng `60s`**: hoặc cắt bỏ hẳn nhánh phụ để đi sâu trọn vẹn 1 trục cốt lõi, hoặc giữ đủ mạch nhân–quả tự nhiên (`~85–115s`, vẫn chuẩn Shorts `<= 180s`).
   - Với `goc_nhin_vu`: có giữ đúng luận điểm gốc (`vu_raw_thesis`) và ngôi xưng `"tôi"` sắc sảo, không bị loãng thành văn thuyết minh bách khoa vô danh không?
2. **Kiểm Chứng Số Liệu & Phép Quy Đổi (25 điểm):**
   - Kiểm tra mọi phép tính, tỷ lệ quy đổi đời thường (`Tangible Ratio`, gấp `N` lần, `%`, tỷ giá, tổng/hiệu).
   - Xác minh số liệu/năm/tên riêng nhất quán giữa `editorial_article.md`, `long`, `short`, `thumbnail` và `title_options` (không được nói một đằng ở bài viết, một nẻo ở video).
   - Cờ đỏ mọi khẳng định định lượng thiếu nguồn hoặc có dấu hiệu suy đoán/bịa số.
3. **Hook 0–30s & Nhịp Retention (20 điểm):**
   - **`0–5s` (Click Confirmation):** 1–2 câu mở đầu có xác nhận ngay lời hứa của Tiêu đề + Thumbnail bằng cảnh/nghịch lý/con số đếm được không? Cấm chào hỏi, cấm dẫn nhập trừu tượng hoặc rào trước đón sau.
   - **`5–15s` (Stakes / Contrast):** Có đẩy ngay mức độ ảnh hưởng hoặc tương phản sắc nét để giữ người xem không?
   - **`15–30s` (Open Loop):** Có đặt câu hỏi bỏ ngỏ hoặc hé lộ nút thắt/giá trị giải mã ở phần sau để kéo người xem vượt mốc 30s không? *(Với Short `9:16`, kiểm tra độ nén trọn 3 nhịp trong `0–10s` đầu).*
   - Các hồi giữa có bị lê thê, liệt kê khô khan, mất câu móc chuyển hồi, hay tụt nhịp không?
   - Phần kết có khép vòng gọn về hình ảnh/câu hỏi mở bài và tuân thủ chuẩn **Kết Bài 2 Nhịp (`AGENTS.md`)** không?
     - Với **Video Dài (`long_16x9`)** (trừ kênh nghe ngủ `kosmos_nauka_pl`): bắt buộc theo đúng thứ tự **[Nhịp 1: Câu hỏi chốt chia phe / thước đo tranh luận (hoặc nhận định thực địa sắc lạnh)] → [Nhịp 2: Mời người xem để lại bình luận hoặc yêu cầu chủ đề tiếp theo dưới phần bình luận + Lời cảm ơn ngắn gọn ở `4–5s` cuối]** (cấm đặt lời cảm ơn dài trước câu hỏi làm sụt AVD, cấm xin Like/Subscribe sáo rỗng); đồng thời `pinned_comment` có cả câu hỏi tranh luận lẫn lời mời đề xuất chủ đề.
     - Riêng kênh Nhật (`hokai_keizai_jp`), kiểm tra đủ cặp **"Chuẩn mực thống kê xã hội (`世間の普通`) vs. Điều khoản/Thời hạn ngầm"** và câu hỏi thước đo kích hoạt bình luận (`ツッコミ余地`) ở Nhịp 1 trước câu mời bình luận/yêu cầu & cảm ơn (`ご視聴ありがとうございました`).
     - Với **Video Ngắn (`short_9x16`)** và kênh nghe ngủ **`kosmos_nauka_pl`**: kiểm tra đảm bảo **không** chèn outro cảm ơn / kêu gọi bình luận dài vào voiceover (với Teaser Short `hokai_keizai_jp`, ưu tiên vùng `210–340` ký tự ≈ `34–48s` và đuôi trỏ `関連動画` `<= 35` ký tự để giữ AVP `>70%`).
4. **Khẩu Ngữ TTS, Ngôn Từ Đại Chúng & Tự Nhiên Theo Thị Trường (15 điểm):**
   - Câu thoại có quá dài gây hụt hơi khi đọc TTS không? Ký hiệu số/tiền tệ có viết chuẩn (`%`, `$`, `€`, `°C`, `m²`) không?
   - **Cổng Ngôn Từ Đại Chúng (Plain-Language Gate — Chặn mức `High`):** Kiểm tra gắt cả lời đọc (`narration`) lẫn chữ trên đồ họa (`kinetic_overlay`, `thumbnail`, `title_options`) để loại bỏ sạch các thuật ngữ thống kê/tài chính/báo cáo học thuật gây khựng tai với số đông người xem phổ thông (ví dụ: *"lương trung vị"*, *"phân vị"*, *"độ lệch chuẩn"*, *"hồi quy / nội suy / ngoại suy"*, *"tăng trưởng kép / CAGR"*, *"YoY / QoQ"*, *"bất đối xứng thông tin"*, *"biên độ dao động"*, *"tối ưu hóa nguồn lực"*). Bắt buộc chuyển sang từ ngữ đời thường dễ hiểu ngay trong 1 giây (*"mức lương phổ biến / mặt bằng lương thực tế"*, *"nhóm tốp đầu / nhóm giữa"*, *"tăng đều mỗi năm"*, *"so với cùng kỳ năm ngoái"*).
   - Soi "mùi AI / văn dịch" tinh vi không nằm trong danh sách từ cấm cứng (câu đối xứng giả tạo, khẩu hiệu sáo rỗng, lặp cấu trúc *"không chỉ... mà còn..."*).
   - Với kênh ngoại (`ja`/`pl`): kiểm tra độ tự nhiên ngôn ngữ đích (`です・ます調` / báo chí Ba Lan) và độ khớp nghĩa sát trong `bilingual_review.md`.
5. **Độ Khớp Đóng Gói Tiêu Đề ↔ Thumbnail ↔ Nội Dung (15 điểm):**
   - Tiêu đề và chữ trên Thumbnail có bổ trợ nhau (không lặp nguyên văn, Thumbnail nêu kết cục sốc còn Tiêu đề hỏi cơ chế) và có hứa đúng điều kịch bản thực sự giải đáp không?
   - Kiểm tra cân bằng cặp ngoặc `【...】` / `「...」` trên mọi `title_options`, không lọt `#hashtag` vào tiêu đề, và toàn bộ `hashtags` / `youtube_tags` khớp đúng thực thể & tệp khán giả của tập (không rò rỉ tag tập cũ hoặc gắn `#組織論` vào bài tiêu dùng cá nhân).

### Bước 2 — Phân Cấp Lỗi & Bắt Buộc Tự Vá Trước Khi Qua Cổng

Subagent phân loại mọi phát hiện theo 3 mức:
- **`Critical`** *(trùng chủ đề/chủ thể cốt lõi với tập đã làm hoặc đang làm trên kênh mà không có góc phân tích mới, sai sự thật/phép tính, mâu thuẫn số liệu, lệch luận điểm gốc, vi phạm pháp lý/chủ quyền, hỏng logic nặng)* -> **Chặn cứng (`REVISE_REQUIRED`)**.
- **`High`** *(hook 0–30s yếu/lê thê, 0–5s không khớp lời hứa Tiêu đề–Thumbnail, thiếu open loop trước mốc 30s, câu mở ý lệch dẫn chứng, nén/cắt cộc cơ học ở Short làm đứt mạch nhân–quả hoặc cụt ý, lặp ý nặng, câu đọc hụt hơi TTS, mùi AI/văn dịch lộ rõ, tiêu đề–thumbnail lặp chữ hoặc hứa hão)* -> **Chặn cứng (`REVISE_REQUIRED`)**.
- **`Medium`** *(tối ưu câu chữ/nhịp chuyển nhỏ)* -> Khuyến nghị sửa gọn.

**Điều kiện đạt `Status: PASSED`:**
- `Overall Score >= 80/100`
- `Critical: 0` và `High: 0`

Nếu kết quả vòng 1 là `REVISE_REQUIRED`:
1. Agent chính **bắt buộc sửa trực tiếp** vào các file bản thảo tương ứng (`editorial_article.md`, `long/script_draft.json`, `short/script_draft.json`, `bilingual_review.md`...).
2. Ghi rõ từng mục đã sửa vào phần `## Revisions Applied` trong `script_review_report.md` (nếu sửa lớn trên `>= 3` cảnh hoặc có lỗi `Critical`, gọi Subagent `research` re-check vòng 2).
3. Chỉ chuyển dòng trạng thái cuối cùng sang `Status: PASSED` sau khi toàn bộ lỗi `Critical` và `High` đã được xử lý triệt để.

### Bước 3 — Lưu Biên Bản Chuẩn (`script_review_report.md`)

Lưu tại `<episode_root>/script_review_report.md` (hoặc `<run_dir>/script_review_report.md` với kênh đơn luồng) theo cấu trúc tối thiểu:

```markdown
# Independent Script Review Report — <episode_slug>

- Channel: <channel_id>
- Reviewer: Independent Subagent (`research`)
- Overall Score: <XX>/100
- Counts: Critical: <n> | High: <n> | Medium: <n>
- Status: <REVISE_REQUIRED hoặc PASSED>

## 5-Axis Scorecard
1. Logic & Topic-Evidence Alignment: <x>/25
2. Fact & Math Integrity: <x>/25
3. Hook 0–30s & Retention Pacing: <x>/20
4. TTS Speakability & Natural Tone: <x>/15
5. Packaging Alignment (Title/Thumb/Script): <x>/15

## Findings
- [Critical/High/Medium] [File / Scene #]: Mô tả lỗi cụ thể → Đề xuất sửa.

## Revisions Applied
- Ghi rõ các chỉnh sửa đã thực hiện (nếu có) và xác nhận kết quả cuối:
Status: PASSED
```

*(Lưu ý kỹ thuật: `compliance_guard.validate_script_review_report()` đọc dòng `Status:` **cuối cùng** trong file; nếu vẫn còn `REVISE_REQUIRED` hoặc file `< 180` ký tự, cả `audit-draft` lẫn `video_builder.py` sẽ tự động chặn.)*
