# Kiến Trúc Trích Xuất Skill Từ Kênh / Video & Đánh Giá Các Repo Mã Nguồn Mở

Tài liệu phân tích kỹ thuật cách các nền tảng (như dịch vụ *Train ngách riêng* của `h2dev.ai.vn` và bộ skill 2 mảnh kiểu *Bảo Bối Audio*) bóc tách công thức của một kênh YouTube thành bộ Skill tái sử dụng, kèm bảng đối chiếu các GitHub repository mã nguồn mở đã kiểm chứng.

---

## 1. Giải Phẫu Quy Trình Trích Xuất Skill Kiểu `h2dev.ai.vn/train` & Bộ Đôi Skill `kichban` + `tieu-de-thumb`

Khi nhận 3–5 link kênh đối thủ (hoặc danh sách video breakout), quy trình trích xuất thực chiến không dựa vào "AI đoán mò từ tiêu đề", mà chạy qua **4 bước đo lường thực chứng**:

1. **Đối chứng Nhóm Thắng vs Nhóm Thua (Winners vs Underperformers):**
   - Tách 25% video cao view nhất và 25% video thấp view nhất trên cùng kênh để loại bỏ thiên kiến quy mô kênh.
   - Tìm biến số tạo bứt phá: thời lượng video (ví dụ 56 phút thắng 34 phút 4 lần), chủ thể trong tiêu đề (*Cả lớp / Hoa khôi* thắng *Bạn cùng phòng* 3,6 lần), cặp từ khóa/ngoặc vuông (`【地図でわかる】`, `なぜ`).
2. **Đo DNA Văn Phong & Cấu Trúc Từ Transcript Gốc:**
   - Rút phụ đề gốc (`-orig` `json3`) để đo tốc độ đọc thật (`WPM` / `ký tự/phút`), độ dài câu trung bình (ví dụ ~19,4 từ/câu để đọc TTS mượt), mật độ thoại/trích dẫn, và chia tỷ lệ % độ dài cho từng hồi từ Hook (3%) đến Cao trào (20%) và Kết (10%).
3. **Đo Nhịp Dựng Hình & Âm Thanh (Visual & Edit DNA):**
   - Dùng `ffmpeg` phát hiện thay đổi cảnh (`select='gt(scene,0.30)'`) trên 60–90 giây đầu để đo số lần cắt cảnh mỗi phút (`cuts/min`) và phân loại dây chuyền tái tạo hình ảnh sạch (`code_map_3d`, `code_2d_infographic`, `audio_storytelling`, `multi_source_broll`).
4. **Đóng Gói Thành Bộ Đôi Skill Tách Khâu + Luật Chống Reup:**
   - **Skill 1 (`kichban-<ngach>`):** Nắm khung khối, định mức từ từng khối, luật văn hóa bản địa và ma trận xoay vòng 5 trục chống lặp hàng loạt (*Inauthentic Content*).
   - **Skill 2 (`tieu-de-thumb-<ngach>`):** Chứa hàm cắt 3 lát (`200 từ đầu` + `mốc 65%` + `200 từ cuối`) để đọc kịch bản dài mà không tốn token, 4 công thức tiêu đề đối chứng và quy chuẩn metadata YouTube sạch.

---

## 2. Đánh Giá 5 GitHub Repository Trích Xuất Skill Từ Video & Kênh `[Đã kiểm chứng thực tế]`

Toàn bộ các repo dưới đây đã được kiểm tra trực tiếp qua GitHub API và công cụ kiểm định `skill-hunter/scripts/hunt_skills.py` (không chứa payload mã độc):

| Repository | Stars / License / Cập nhật | Trích xuất cái gì? | Điểm mạnh | Giới hạn / Lưu ý khi dùng |
|---|---|---|---|---|
| **[kelano86/reverse-video](https://github.com/kelano86/reverse-video)** | 20 ★ · MIT · `2026-12-01` | **Phong cách dựng hình & âm thanh** (cuts, shot lengths, WPM, bảng màu, font, SFX/BGM bằng AST + CLAP local) → `teardown.md` + `style.json` | **Miễn phí 100%, không API key**, đo số liệu cực chi tiết trước rồi mới nhìn contact sheet | Chạy model âm thanh local cần tải ~1,2 GB lần đầu; `scripts/measure.py` hardcode đường dẫn `.claude/` (cần chỉnh nếu nạp sang Antigravity) |
| **[Mohcen56/ytb-research-skills](https://github.com/Mohcen56/ytb-research-skills)** | 134 ★ · MIT · `2026-12-02` | **Phân tích toàn kênh & video đơn lẻ** (`channel-analysis`, `video-breakdown`, `breakout-detector`, `hook-machine`) | Phương pháp rất hay: chia nhóm **Winners vs Rest**, trích 20s hook đầu và đọc contact sheet 2s/frame | Một số lệnh trong `tools/yt.py` cần `YouTube Data API key`; đặt tên tool kiểu Claude Code (`AskUserQuestion`, `TodoWrite`) |
| **[heygen-com/hyperframes](https://github.com/heygen-com/hyperframes)** (`skills/reverse-any-video`) | 94.605 ★ · Apache-2.0 · `2026-12-02` | **Tái tạo từng frame video** sang dự án HTML/CSS chỉnh sửa được | Đo jump-cut chính xác từng frame (`measure cuts`), kiểm tra sai khác `diff` từng giây | Nhánh `reverse-any-video` là **tính năng Pro trả phí** của HyperFrames và hướng tới *remake* từng frame (cẩn thận khi áp dụng cho video bên thứ 3) |
| **[Lum1104/video-to-skill](https://github.com/Lum1104/video-to-skill)** | 71 ★ · MIT · `2026-11-29` | Biến **video hướng dẫn / khóa học / playlist** thành Skill thực hành có dẫn chứng timestamp | Kiến trúc pipeline chặt chẽ (`Analyze → Decompose → Author → Review`) có bước critic kiểm tra lại | Thiết kế cho **video dạy học/tutorial** (chuyển quy trình trong video thành bài học), không chuyên cho chiến lược tăng trưởng/CTR YouTube |
| **[TubeLabHQ/youtube-research-skills](https://github.com/TubeLabHQ/youtube-research-skills)** | 428 ★ · JS · `2026-11-21` | **Reverse-engineer kênh & ngách** (`reverse-engineer-channel`, `reverse-engineer-niche`, đào comment, soi kiếm tiền) | Rất mạnh về phân tích chiến lược ngách, công thức tiêu đề/thumbnail và tìm lỗ hổng kiếm tiền | Phụ thuộc tài khoản **TubeLab MCP trả phí** |

---

## 3. Giải Pháp Nội Bộ Kết Hợp Trên `D:\social-video-pipeline`

Thay vì phải ghép thủ công 3–4 repo ngoài và dính phụ thuộc API key hay đường dẫn `.claude/`, `D:\social-video-pipeline` đã tích hợp sẵn công cụ nội bộ kết hợp tinh hoa của các mô hình trên:

1. **Săn hành lang ngoại khớp thị trường (`niche_arbitrage_scanner.py matchmake`):** Tự tìm các kênh/ngách từ `EN`, `KO`, `ES` phù hợp với gu khán giả `JA` (Connected TV, 17–25 phút, kỹ thuật/địa kinh tế) và `ID` (18–35 phút kể chuyện hàng hải/văn minh cổ đại/lịch sử thương mại) và kiểm tra trước xem kênh gốc đã auto-dub chưa.
2. **Tự động bóc tách thành Bộ Đôi Skill (`channel_skill_extractor.py`):**
   - Không cần YouTube API key.
   - Chống lỗi HTTP 429 khi lấy phụ đề bằng cách chỉ tải **1 track `json3` gốc duy nhất**.
   - Tự động xuất báo cáo `channel_dna_report.md` + 2 gói skill **`kichban-<slug>.zip`** và **`tieu-de-thumb-<slug>.zip`** đã khóa sẵn chuẩn `AGENTS.md` (cấm `<`/`>`, cổng Hoàng Sa & Trường Sa, và luật chống reup YPP).
