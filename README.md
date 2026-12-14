# Multi-Channel Social Video Monetization Studio (`D:\social-video-pipeline`)

Hệ thống quản trị **Đa Kênh độc lập**, dự báo xu hướng / quét Telegram OSINT, kiểm duyệt pháp lý YouTube YPP & EDSA, lồng tiếng phòng thu **VieNeu-TTS 48kHz** và xuất video ngắn `9:16` (`62–85s`) + dự án **CapCut Desktop** tự động 100% trên **Antigravity**.

## 1. Danh Mục Các Kênh Độc Lập (`config/channels/<channel_id>.json` & `data/<channel_id>.db`)

| Channel ID | Tên Kênh & Watermark | Nguồn Thu Thập Đặc Thù | Giọng Chuẩn (VieNeu 48kHz) | Cấu Hình & Sổ SQLite Riêng |
| :--- | :--- | :--- | :--- | :--- |
| `tech_decode` *(mặc định)* | **Giải Mã Công Nghệ** (`@GiaiMaCongNghe`) | Google News + Trend Arbitrage YouTube (`src/trend_forecaster.py`) | `Quốc Tuấn` / `Thiên Minh` (`--style thoi-su`, `-16 LUFS`) | `config/channels/tech_decode.json` + `data/channel_registry.db` |
| `conflict_osint` *(kênh riêng)* | **Bàn Cờ Tác Chiến** (`@BanCoTacChien`) | **Telegram OSINT đa chiều** (`t.me/s/...` + MTProto tùy chọn) đối chiếu chéo **Defense Blog / The War Zone / Naval News** (`src/telegram_ingestor.py`) + Đồ họa chiến thuật tự vẽ (`src/tactical_graphics.py`) | `Phạm Tuyên` / `Quốc Tuấn` (`--style podcast`, `-14 LUFS`) | `config/channels/conflict_osint.json` + `data/conflict_osint.db` |
| `goc_nhin_vu` *(kênh cá nhân)* | **Góc Nhìn Của Vũ** (`@GocNhinCuaVu`) | **Luận điểm gốc của Vũ (*"ý của tôi"*)** trên 4 trục (Kinh tế - Kinh doanh, Công nghệ - AI, Xã hội - Đời sống, Thời cuộc quốc tế) qua quy trình **2 bước duyệt** (`src/commentary_studio.py`): xuất bộ đôi `editorial_article.md` + Video `9:16` + CapCut | `Phạm Tuyên` (`104 Hz` nam trầm Bắc, xưng `"tôi"`, `1.02x`, `-14 LUFS`, nền `editorial`) | `config/channels/goc_nhin_vu.json` + `data/goc_nhin_vu.db` |

## 2. Kiến Trúc 6 Giai Đoạn Chuẩn Bật Kiếm Tiền (Anti-Ban, Anti-Reused-Content & EDSA Safe)

1. **`src/channel_manager.py [--channel <id>]` — Quản trị Đa Kênh & Định hình Phong cách**
   - Tách biệt hoàn toàn hồ sơ DNA, hạn ngạch tuyến nội dung (*Pillar Quota*) và cơ sở dữ liệu chống trùng lặp nguồn video (`yt:...`, `tg:<channel>/<msg_id>`, `tt:...`) giữa từng kênh.
2. **Thu Thập & Dự Báo Trước Khi Lên Ý Tưởng**
   - **Kênh Công nghệ (`tech_decode`):** `src/trend_forecaster.py forecast` tính điểm chênh lệch xu hướng quốc tế so với độ bão hòa Việt Nam (*Trend Arbitrage Score*).
   - **Kênh Điểm nóng Chiến sự (`conflict_osint`):** `src/telegram_ingestor.py scan` quét trực tiếp các kênh Telegram OSINT quốc tế (`@clashreport`, `@liveuamap`, `@rybar_in_english`, `@warmonitors`), lọc cứng từ khóa máu me/nhạy cảm, bóc link CDN `.mp4`/ảnh trực tiếp và đối chiếu chéo với 3 hãng tin quốc phòng lớn (*Defense Blog*, *The War Zone*, *Naval News*).
3. **Đăng Ký Luận Điểm Phân Tích Gốc (`channel_manager.py add-idea`) → Tải Đa Nguồn B-Roll + Vẽ Thẻ Hồ Sơ Chiến Thuật**
   - Kênh Chiến sự kết hợp `2–3` clip thực địa/ngoại giao sạch từ Telegram (`telegram_ingestor.py download`) với clip đồ họa **Tactical HUD Briefing `1080x1920`** tự sinh bằng `src/tactical_graphics.py` (sạch 100% bản quyền & tuyệt đối không dính rủi ro bản đồ sai chủ quyền).
4. **`src/compliance_guard.py` — Cổng Kiểm Duyệt Pháp Lý 2 Lớp (YouTube YPP + Nghị định 147/2024 + EDSA)**
   - Ép thời lượng chuẩn phóng sự ngắn `62–85s` (`190–305` từ), tối thiểu `12–14` nhát cắt liên tục `<= 4.5s`, tỷ lệ trích xuất mỗi nguồn bên thứ ba `<= 55–67%`, bắt buộc có từ khóa phân tích nguyên lý/chiến thuật/hậu cần, chặn từ mạo danh báo chí (*Nghị định 147*), từ vi phạm chủ quyền bản đồ (*Nghị định 14/2022*) và cảnh bạo lực máu me.
5. **`src/video_builder.py` — Lồng Tiếng `VieNeu-TTS 48kHz` & Dựng MP4 `9:16` Sub Trắng-Vàng**
   - Tự động gọi `D:\vndub\vndub\vndub.cmd speak --engine vieneu --style thoi-su --lufs -16`, chia phụ đề nhịp 4 từ/cụm chữ trắng viền đen chỉ tô vàng `#FFEA00` vào con số và từ khóa đắt giá, kèm thẻ luận điểm `CalloutCard` đánh số và watermark kênh.
6. **`src/capcut_deployer.py` — Đẩy Dự Án 5 Lớp Kèm Keyframe Zoom Vào CapCut Desktop**
   - Xuất đồng thời bản nháp hoàn chỉnh (`main_video` có keyframe zoom mượt, `voiceover_vi`, `brand_tag`, `callouts`, `subtitles_vi`) vào thẳng CapCut Desktop.
