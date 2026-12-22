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

> **Lưu ý:** bảng kênh ở mục 1 là lịch sử. Danh sách kênh thực tế luôn đọc từ `config/channels/*.json`:
> `uv run python src/studio_pipeline.py validate-configs` (hoặc `describe --channel <id>`).

## 3. Đăng YouTube Đa Kênh: OAuth Riêng Từng Kênh, Hàng Chờ Duyệt & Lịch Đăng

Mọi lệnh dưới đây là `uv run python src/youtube_publisher.py <lệnh>` (thêm `--json` để Claude đọc kết quả).

### 3.1 Thêm kênh mới
1. Tạo `config/channels/<channel_id>.json` (chép từ một kênh cùng thị trường rồi sửa `channel_id`, `channel_name`,
   `brand_tag`, `target_market`, `language`, `content_pillars`...) và skill kênh mỏng `.agents/skills/<skill>/SKILL.md`.
2. Kiểm tra: `uv run python src/studio_pipeline.py validate-configs --strict-exit`.
3. Khóa kênh nội bộ với kênh YouTube thật: `bind-channel --channel <id> --yt-channel-id UC... --handle @...`.

### 3.2 Xác thực OAuth (YouTube Data API v3) — mỗi kênh một token
1. Google Cloud Console → bật **YouTube Data API v3** → tạo OAuth client loại *Desktop app* → tải JSON về
   `config/youtube_oauth_client_secret.json` (đã nằm trong `.gitignore`).
2. `oauth-login --channel <id>` → đăng nhập đúng tài khoản/brand account của kênh đó. Token lưu riêng ở
   `data/oauth_upload_tokens/` (không commit) và mã `UC...` được khóa: token của kênh A không thể upload vào kênh B.
3. `oauth-status` để xem kênh nào đã kết nối và có khớp `UC...` không.

### 3.3 Hàng chờ duyệt (human-in-the-loop)
- Bật bắt buộc duyệt cho **mọi kênh**: `review-policy --set-global on`; hoặc từng kênh trong JSON:
  `"publish_policy": {"require_human_approval": true}` (giá trị riêng của kênh thắng cài đặt toàn cục).
- `review-queue [--channel <id>] [--write-sheets]` → danh sách MP4 đã render chưa đăng kèm trạng thái
  `pending / approved / stale / rejected / not_required`; `--write-sheets` ghi `review_sheet.md` cạnh mỗi
  `script_plan.json` (tiêu đề, mô tả, tag, thumbnail, lịch, lỗi chặn) để đọc trước khi duyệt.
- `approve --plan <script_plan.json> --reviewer <tên> [--title-index N] [--thumb-name ...] [--publish-at 2026-12-20T19:30 | --auto-slot]`
- `reject --plan <script_plan.json> --note "lý do"` (bị từ chối thì luôn chặn upload, kể cả kênh không bắt buộc duyệt).
- Bản duyệt gắn với **mã vân tay MP4 + digest metadata**: render lại hoặc sửa tiêu đề/mô tả/tag/thumbnail sau khi
  duyệt → trạng thái `stale`, phải duyệt lại. `upload`, `auto-publish`, `batch-upload`, Publish Hub (`serve`) và
  uploader trình duyệt đều đi qua cùng cổng này; `batch-upload` bỏ qua video chưa duyệt, `auto-publish` trả về
  `awaiting_approval` thay vì upload.

### 3.4 Lịch đăng theo kênh
Mặc định dùng giờ vàng theo thị trường. Muốn lịch riêng, thêm vào JSON kênh (giờ địa phương của khán giả):

```json
"publish_policy": {
  "schedule": {
    "utc_offset": "+09:00",
    "long":  {"times": ["19:30"], "weekdays": ["tue", "fri"]},
    "short": {"times": ["12:00"]}
  }
}
```

`approve --auto-slot` / `auto-publish --privacy scheduled` chọn slot trống kế tiếp (cách slot đã hẹn ≥ `min_gap_hours`),
lưu theo giờ VN và gửi lên YouTube dưới dạng `privacyStatus=private` + `publishAt` (UTC).
`utc_offset` là độ lệch cố định — kênh châu Âu cần tự đổi `+01:00`/`+02:00` khi đổi giờ mùa hè.

### 3.5 Đăng
- Thử trước, không upload: `auto-publish --plan <...> --privacy scheduled --dry-run`.
- Đăng thật: `upload --plan <...> --privacy scheduled --publish-at <...>` hoặc `batch-upload --channel <id>`.
- Quota mặc định của YouTube Data API là 10.000 đơn vị/ngày cho **mỗi Google Cloud project** — mọi kênh dùng chung
  một OAuth client là chia chung quota này, và `videos.insert` là lệnh tốn quota nhất (xem bảng chi phí hiện hành
  trong tài liệu YouTube Data API). `batch-upload` tự dừng khi hết quota; phần còn lại giữ `ready` cho ngày sau.
- Project OAuth chưa qua **audit của Google** thì video upload qua API bị khóa ở chế độ riêng tư; cần gửi
  "YouTube API Services – Audit and Quota Extension Form" để video được công khai / hẹn giờ công khai.

### 3.6 Dùng với Claude
Skill [`youtube-channel-manager`](.agents/skills/youtube-channel-manager/SKILL.md) hướng dẫn Claude đọc tổng quan kênh,
chạy 7 giai đoạn, rồi đưa video vào hàng chờ duyệt. Claude chỉ chạy `review-queue`, `--dry-run` và soạn `review_sheet.md`;
`approve` và upload thật chỉ khi bạn đồng ý rõ trong phiên.

Test (không gọi API thật): `uv run python -m unittest discover -s tests`.
