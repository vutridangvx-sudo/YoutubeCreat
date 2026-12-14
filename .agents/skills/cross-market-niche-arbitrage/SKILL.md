---
name: cross-market-niche-arbitrage
description: >-
  Săn ngách bứt phá (outlier) xuyên biên giới, kiểm tra rủi ro bản quyền / Reused Content / Inauthentic Content
  khi reup, đo độ trống thị trường ở nhiều ngôn ngữ (VI, EN, JA, ES, KO, DE, PT, FR) và sinh bộ SKILL.md
  bản địa hóa an toàn YPP trên nền tảng D:\social-video-pipeline. Dùng khi người dùng nói "tìm ngách",
  "săn ngách ngoại", "tìm video outlier", "kiểm tra khả năng reup", "đem ngách này sang Nhật/Mỹ/Việt Nam",
  "cross-market arbitrage", hoặc gọi /arbitrage. KHÔNG dùng khi người dùng yêu cầu dựng ngay 1 tập cụ thể
  cho kênh đã chốt ý tưởng (ví dụ kênh goc_nhin_vu).
---

# Cross-Market Niche & Format Arbitrage (`niche_arbitrage_scanner.py`)

Quy trình tự động 4 bước để **tìm ngách đã thắng tại thị trường nguồn → kiểm định khả năng nhân bản sạch YPP → đo khoảng trống ở các thị trường đích → sinh bộ Skill sản xuất bản địa hóa**.

> **Nguyên tắc sống còn (Anti-Reup YPP Law):**
> Không bao giờ reup thô hoặc chỉ dịch phụ đề + lồng tiếng AI đè lên video của bên thứ ba (dù crop/lật hình vẫn trượt xét duyệt YouTube YPP vì *Reused Content* & *Inauthentic Content*). Thay vào đó, luôn dùng **Format Arbitrage**: giữ khung xương tâm lý + nhịp kể chuyện + công thức packaging từ outlier gốc, rồi viết mới 100% lời thoại bản địa và dựng mới 100% phần hình bằng các engine sạch của `D:\social-video-pipeline`.

---

## 1. Quy Trình Thực Thi 4 Bước

### Bước 0 (Bắt Buộc Trước Khi Quét) — Kiểm Định Tâm Lý Khán Giả Tại Thị Trường Đích (Target Audience Psychology Gate)

**Nguyên tắc chống "Bẫy Khoảng Trống Ảo" (False Vacuum Trap):**
Không bao giờ thấy một ngách ở thị trường đích có `0 đối thủ` rồi mặc định đó là mỏ vàng. Rất nhiều ngách trống đơn giản vì **tâm lý người xem ở quốc gia dự định lập kênh không thích thể loại hoặc kiểu dẫn chuyện đó**.

Trước khi chọn từ khóa quét, luôn kiểm tra hồ sơ tâm lý khán giả của thị trường đích (không tốn lượt gọi mạng):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scan-market --market <ja|id|vi|en|es|ko> --list-genres
```

Lệnh này tự in ra **Audience Psychology Profile** (top thể loại khán giả sở tại chuộng nhất, thể loại kém hợp dễ dính bẫy trống ảo, động lực tâm lý, bối cảnh xem và điều cần tránh) cùng điểm `Psych Fit` cho từng trụ cột. Ưu tiên quét các thể loại `HIGH_FIT` với thị trường lập kênh (xem bảng chi tiết trong `references/market-localization-matrix.md`).

### Bước 1 — Quét Radar Đa Thể Loại (12+ Thể Loại × 6 Thị Trường) hoặc Săn Outlier (`scan-market` / `matchmake` / `discover`)

Ưu tiên dùng **Radar Đa Thể Loại (`scan-market`)** để quét rộng 12+ thể loại (*Tâm lý học, Sức khỏe/Y học, Tài chính cá nhân, Truyện Audio/Kinh dị, True Crime/Sinh tồn, Khoa học/Vũ trụ, Lịch sử/Bí ẩn, Thiên nhiên/Động vật, Công nghệ/AI, Văn hóa/Ẩm thực, Chân dung/Thể thao, Xếp hạng/Ranking, Kinh tế/Bản đồ*) tại 6 thị trường (`ja`, `id`, `en`, `vi`, `es`, `ko`), tránh bó hẹp vào một thể loại tài liệu/kinh tế duy nhất:

```powershell
# Xem danh sách đầy đủ thể loại & trụ cột của 1 thị trường (không cần gọi mạng)
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scan-market --market en --list-genres

# Quét đa thể loại (có thể lọc --genres hoặc thêm --from-trends để bắt ngách mới nổi ngoài danh sách mồi)
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scan-market `
  --market en `
  --genres psychology health_medical true_crime stories_horror nature_survival `
  --from-trends `
  --window month `
  --per-query-limit 5 `
  --out "D:\social-video-pipeline\runs\arbitrage\en_multigenre_radar.json"
```

Hoặc quét hành lang chéo đa thể loại cho bất kỳ thị trường nào trong 6 thị trường (`en`, `vi`, `ja`, `id`, `es`, `ko`):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" matchmake `
  --target-market vi `
  --window month `
  --out "D:\social-video-pipeline\runs\arbitrage\vi_matchmake.json"
```

Khi đã có từ khóa ngách cụ thể, chạy `discover` theo chu kỳ **7 ngày (`--window week`)** hoặc **30 ngày (`--window month`, mặc định)**:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" discover `
  --query "<từ khóa ngách nguồn>" `
  --window month `
  --max-subs 200000 `
  --min-outlier 2.0 `
  --limit 10 `
  --out "D:\social-video-pipeline\runs\arbitrage\<slug>\discover.json"
```

- Chọn `--window month` (30 ngày qua) để săn các ngách đã chứng minh sức bền; chọn `--window week` (7 ngày qua) để bắt sớm các format vừa chớm bùng nổ; thêm `--from-trends --geo US` để lấy từ khóa mồi từ Google Trends hoặc `--channel-url` để đo riêng 1 kênh đối thủ.
- Mỗi lần chạy, `niche_arbitrage_scanner.py` lưu snapshot lượt xem vào `D:\social-video-pipeline\data\niche_arbitrage.db`. Khi chạy lại theo lịch **hàng tuần / hàng tháng** (qua `/schedule`), hệ thống tự tính **`views_gain_7d`**, **`views_gain_30d`**, **`observed_views_per_week`** và **`observed_views_per_month`** (bỏ qua nhiễu ngắn hạn dưới 24 giờ).

### Bước 2 — Kiểm Định Reup, Đa Ngôn Ngữ & Đo Khoảng Trống Đa Thị Trường (`audit`)

**Quan trọng:** Thay vì phụ thuộc hoàn toàn vào dịch máy từng từ, Agent **luôn tự chuyển ngữ sang cụm từ tìm kiếm tự nhiên bản địa** cho từng thị trường đích qua `--market-query lang="..."`:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" audit `
  --query "<từ khóa ngách nguồn>" `
  --window month `
  --url "<link video outlier tiêu biểu nếu đã chọn>" `
  --source-market en `
  --target-markets vi ja es `
  --market-query vi="<cụm từ tìm kiếm tự nhiên tiếng Việt>" `
  --market-query ja="<cụm từ tìm kiếm tự nhiên tiếng Nhật>" `
  --market-query es="<cụm từ tìm kiếm tự nhiên tiếng Tây Ban Nha>" `
  --out "D:\social-video-pipeline\runs\arbitrage\<slug>\arbitrage_report.json"
```

Bước này kiểm tra tự động:
1. **Multi-Language Audio Check:** Phát hiện video gốc đã gắn sẵn track âm thanh ở thị trường đích chưa (`already_dubbed_by_source` → trừ `-25` điểm nếu chính chủ đã phủ ngôn ngữ đó).
2. **Reup vs. Format Clonability:** Khóa `raw_reup_allowed = false`, kiểm tra `HIGH_STRIKE_ENTITIES` và `BLOCKED_CATEGORIES`, đồng thời phân loại dây chuyền tái tạo hình ảnh sạch (`code_map_3d`, `code_2d_infographic`, `audio_storytelling`, `multi_source_broll`).
3. **Target Market Gap & Audience Psychology Ranking:** Chấm `arbitrage_score` (`0–100`) kết hợp chứng cứ cầu từ thị trường nguồn (`0..30`), khoảng trống cung (`0..32`), **độ khớp tâm lý khán giả tại thị trường lập kênh (`audience_fit_pts`, `0..15`)**, tầng RPM (`0..15`) và rào cản gia nhập (`0..8`). Nếu thị trường đích có `0 đối thủ mạnh` + `target_max_views < 5.000` + `LOW_FIT/UNKNOWN`, hệ thống tự gắn cờ **`false_vacuum_risk = true`** (trừ điểm và trả nhãn `FALSE_VACUUM_LOW_FIT` để tránh lập kênh sai gu).

### Bước 3 — Trích Phụ Đề / Hook Từ Top Outlier (Tùy Chọn Khi Cần Đào Sâu)

Trước khi chốt cấu trúc skill cho ngách thắng cuộc, có thể tải nhanh phụ đề tự động của 2–3 video outlier hàng đầu (không tải file video) để phân tích nhịp hook 30 giây đầu và thời lượng từng hồi:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\yt-dlp.exe" --skip-download --write-auto-sub --sub-lang en --sub-format srt -o "D:\social-video-pipeline\runs\arbitrage\<slug>\transcripts\%(id)s.%(ext)s" "<url_outlier>"
```

*(Đọc chi tiết quy tắc chuyển ngữ văn hóa, WPM, đơn vị tiền tệ và kiêng kỵ theo từng quốc gia trong `references/market-localization-matrix.md`.)*

### Bước 4 — Sinh Bộ Skill Bản Địa Hóa & Đóng Gói (`scaffold-skill` hoặc `pipeline`)

Chạy một lệnh `pipeline` duy nhất để nối cả 3 bước (`discover → audit → scaffold-skill`) và đóng gói `.zip` (có thể thêm `--install-workspace-skill` để cài thẳng vào `.agents\skills\`):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" pipeline `
  --query "<từ khóa ngách nguồn>" `
  --window month `
  --source-market en `
  --target-markets vi ja es `
  --market-query vi="<từ khóa VI>" `
  --market-query ja="<từ khóa JA>" `
  --market-query es="<từ khóa ES>" `
  --skill-slug "<ten-ngach-slug>" `
  --zip
```

*(Đổi `--window month` thành `--window week` nếu muốn bắt các ngách vừa nổi trong 7 ngày gần nhất.)*

---

## 2. Kết Nối Sang Sản Xuất Video Sạch Trên `D:\social-video-pipeline`

Tùy `production_mode` và `recommended_archetype` mà `audit` trả về, khai báo đúng `"production_archetype"` trong `config/channels/<channel>.json` để **không bị ép theo khuôn bình luận báo chí của `goc_nhin_vu`**:
- **`code_map_3d` (`map_motion_doc`):** Dùng `src/map_animator.py` + `src/doc_renderer.py`. Với thị trường **Việt Nam (`vi`)**, bắt buộc tuân thủ Nghị định 14/2022/NĐ-CP (`show_vn_islands: true`, đủ Hoàng Sa & Trường Sa, cấm đường lưỡi bò và cấm dùng AI sinh ảnh vẽ bản đồ). Với các **thị trường nước ngoài (`target_market != "vi"`, ví dụ `ja`, `id`, `en`, `es`, `ko`)**, tạm thời bỏ qua quy tắc riêng Hoàng Sa & Trường Sa và xuất bản đồ theo chuẩn quốc tế (`map_standard: "international"`, `show_vn_islands: false`) hoặc chuẩn thị trường mục tiêu.
- **`code_2d_infographic` (`explainer_motion_2d`):** Dùng `remotion/`, `src/doc_renderer.py`, `src/editorial_graphics.py`, `src/web_graphics.py` — cho phép đồ họa 2D/biểu đồ chiếm `60%–100%` với bảng màu riêng theo thể loại (sức khỏe, tài chính, khoa học, ranking).
- **`illustrated_storytelling` (`illustrated_storytelling`):** Dùng chuỗi ảnh minh họa đồng nhất có camera motion (Ken Burns / parallax / AI art) + sound design cho các ngách tâm lý học, triết lý, kinh dị, true crime, tiểu sử — không bị chặn bởi giới hạn ảnh tĩnh `12%`.
- **`audio_storytelling` (`audio_first_ambient`):** Dùng giọng `VieNeu-TTS 48kHz` / Edge TTS + nền dịu nhẹ cho truyện audio, sleep story, truyện ma đêm khuya, podcast kể chuyện dài (`allow_long_ambient_shots: true`).
- **`multi_source_broll` (`documentary_broll` hoặc `editorial_commentary`):** Săn nguồn mới cô lập theo từng tập bằng `src/shot_asset_hunter.py` / `src/trend_forecaster.py hunt-scenes` → duyệt `src/compliance_guard.py audit-sources` → dựng bằng `src/video_builder.py` (tuyệt đối không mượn B-roll giữa các dự án khác nhau theo `src/project_isolation.py`).

Mọi bộ metadata xuất ra (Tiêu đề A/B, Mô tả có Chapters từ `00:00`, `youtube_tags` ≤ 450 ký tự, Thumbnail qua `src/thumbnail_builder.py`) đều phải được kiểm tra bằng `read_file` và **cấm tuyệt đối ký tự ngoặc nhọn** trong tiêu đề, mô tả và tags.
