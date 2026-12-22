---
name: japan-niche-hunter
description: >-
  Săn ngách bứt phá (outlier 7 ngày / 30 ngày), đo độ trống và thẩm định khả năng làm video không lộ mặt (faceless)
  tại thị trường Nhật Bản (mã `ja`, RPM Tier-1.5) bằng `niche_arbitrage_scanner.py`. Dùng khi người dùng nói
  "tìm ngách Nhật", "quét ngách Nhật Bản", "săn outlier Nhật", "ngách view Nhật", "làm kênh tiếng Nhật",
  hoặc gọi /japan-niche, /ngach-nhat. KHÔNG dùng cho thị trường Indonesia/Việt Nam hay khi người dùng chỉ
  yêu cầu dựng lẻ 1 video đã chốt sẵn kịch bản (như kênh goc_nhin_vu).
---

# Japan Niche Hunter — Săn Ngách & Kiểm Định Thị Trường Nhật Bản (`ja`)

Bộ quy trình 4 bước giúp phát hiện **ngách YouTube Nhật Bản đang bứt phá trong 7–30 ngày**, né bẫy kênh Mỹ tự lồng tiếng đa ngôn ngữ (*foreign auto-dub*) và né rủi ro bản quyền khắt khe của luật Nhật Bản, rồi sinh thẳng bộ skill sản xuất bản địa hóa.

> **Đặc thù sống còn của thị trường Nhật Bản (`ja`):**
> - Khán giả xem nhiều trên **TV phòng khách (Connected TV)** + thích **tài liệu 17–25 phút** có logic nhân-quả rõ ràng, vào thẳng vấn đề từ giây 0 (**タイパ / Taipa**).
> - Nhật Bản **không có "Fair Use"** kiểu Mỹ: tuyệt đối cấm cắt ghép anime, show TV, J-Pop hoặc đọc chép Wikipedia (*コピペゆっくり解説* đang bị YouTube Nhật quét *Inauthentic Content* rất mạnh).
> - Chi tiết 40+ từ khóa mồi, công thức tiêu đề, bố cục telop & bảng cấm kỵ xem tại `references/jp-audience-and-seeds.md`.

---

## 1. Quy Trình Săn Ngách 4 Bước Cho Nhật Bản

### Bước 1 — Quét Radar Đa Thể Loại Tại Nhật (`scan-market --market ja`)

Chạy quét **13 trụ cột đa thể loại** tại Nhật trong **30 ngày qua (`--window month`)** hoặc **7 ngày qua (`--window week`)**, không bó buộc vào riêng kinh tế/địa chính trị:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scan-market `
  --market ja `
  --from-trends `
  --window month `
  --per-query-limit 5 `
  --max-channel-probes 3 `
  --out "D:\social-video-pipeline\runs\arbitrage\jp_market_radar.json"
```

*(Dùng `--list-genres` để xem toàn bộ 13 trụ cột: `psychology_habits`, `health_sleep_longevity`, `personal_finance_career`, `horror_urban_legends`, `true_crime_cases`, `nature_deepsea_survival`, `ranking_comparison`, `biography_legends`, `geo_map_history`, `econ_paradox`, `science_mystery`, `urban_infra_cutaway`, `nostalgia_culture` — hoặc lọc nhanh bằng `--genres psychology health_medical true_crime stories_horror`.)*

### Bước 2 — Kiểm Định Chéo & Chống Đụng Hàng Auto-Dub (`audit`)

Khi thấy 1 ngách hoặc video outlier hay từ thị trường khác (`EN` / `VI` / `ZH`) muốn đưa sang Nhật, kiểm tra xem kênh gốc đã gắn sẵn track `ja` chưa và đo mật độ đối thủ Nhật bản địa:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" audit `
  --query "[từ khóa ngách nguồn]" `
  --window month `
  --source-market en `
  --target-markets ja `
  --market-query "ja=[cụm từ tiếng Nhật bản địa có なぜ / 解説 / 地図でわかる]" `
  --out "D:\social-video-pipeline\runs\arbitrage\jp_audit.json"
```

- Nếu `already_dubbed_by_source = True` hoặc `foreign_autodub_intrusion = True`: **không làm lại y nguyên góc rộng đó** — chuyển sang góc gắn với địa lý, kinh tế, đô thị hoặc lịch sử Nhật Bản để giữ lợi thế bản địa (*Local Moat*).

### Bước 3 — Thẩm Định Ngách Nhật Theo 5 Tiêu Chí Bắt Buộc (Qualification Rubric)

Một ngách Nhật được chọn triển khai khi đạt 5 điều kiện linh hoạt theo từng thể loại:
1. **Thời lượng theo dữ liệu outlier của chính thể loại đó:** Không ép cứng 17–25 phút cho mọi thể loại; lấy trung vị thời lượng của các video thắng cuộc (ví dụ: 8–15 phút cho sức khỏe/tâm lý/xếp hạng, 17–25 phút cho tài liệu sâu/true crime, 30–60+ phút cho truyện audio/nghe ngủ).
2. **Độc bản nội dung (vượt *Inauthentic Content*):** Có góc kể chuyện hoặc tổng hợp độc lập, tuyệt đối không đọc chép nguyên văn Wikipedia (*コピペゆっくり解説*).
3. **Tuân thủ kép Luật Bản Quyền Nhật Bản & Chính Sách YouTube YPP (*Copyright + Reused + Inauthentic Content*):** Không dùng clip anime/TV/tin tức Nhật hay nguồn Standard License dễ dính Copyright Strike thủ công; chọn đúng `production_archetype` theo thể loại (`illustrated_storytelling`, `audio_first_ambient`, `explainer_motion_2d`, `map_motion_doc`, `documentary_broll`) thay vì ép mọi kênh vào khuôn B-roll báo chí.
4. **Chuẩn Bản Đồ Quốc Tế / Thị Trường Nhật (`map_standard: "international"`):** Vì đây là kênh xuất bản cho thị trường nước ngoài (`ja`), tạm thời bỏ qua quy tắc gắn nhãn riêng Hoàng Sa & Trường Sa; dựng bản đồ theo chuẩn quốc tế (Natural Earth / ISO / UN) và ngôn ngữ/địa danh tự nhiên của khán giả Nhật (`target_market: "ja"`, `show_vn_islands: false` trên `src/map_animator.py` / `src/doc_renderer.py`), tránh các tranh chấp nhạy cảm không liên quan chủ đề.
5. **Đa dạng hóa RPM & Watch-time:** Mở rộng sang cả các mảng tăng trưởng mạnh tại Nhật ngoài kinh tế/địa chính trị: *Sức khỏe / Giấc ngủ / Lão hóa*, *Tâm lý học / Thói quen*, *Tài chính cá nhân / Tiết kiệm*, *True Crime / Sinh tồn*, *Truyện kinh dị / Audio đêm khuya*, *Thiên nhiên / Biển sâu*, *Ranking / So sánh 3D*.
6. **Phân luồng đúng kênh & Quét hành lang `VI → JA` (`Channel-Fit Routing`):** Chấp nhận quét ý tưởng từ **kênh Việt Nam** (`vi_geo_econ_ja`, `vi_corp_collapse_ja` hoặc `discover --source-market vi`) miễn là chủ đề mang tầm vóc toàn cầu/liên quan Nhật và kiểm chứng lại 100% số liệu gốc. Khi trình ứng viên bắt buộc nêu rõ **chọn đăng vào kênh nào (`map_keizai_jp`, `hokai_keizai_jp`, `doboku_shikumi_jp` cho phát minh Nhật / 黒子技術 / thành tựu khoa học–kỹ nghệ Nhật dành cho thế giới, hoặc `NEW_CHANNEL_OR_SKIP`), trụ cột nào, và lý do phù hợp / loại trừ kênh khác** để không bao giờ trộn quá nhiều chủ đề vào một kênh.
7. **Soi chủ đề & đối thủ trước khi viết nội dung (`Topic-First Taste & Competitor SEO Gate`):** Trước khi soạn thảo kịch bản bất kỳ chủ đề nào cho thị trường Nhật, **bắt buộc** chạy trước 1 lệnh:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" topic-audit --channel "<map_keizai_jp|hokai_keizai_jp>" --topic "<cụm_từ_khóa_tiếng_Nhật>" --pillar "<pillar>"
   ```
   Chỉ chuyển sang viết kịch bản khi `Taste Verdict` đạt `GO_STRONG` / `GO_WITH_ANGLE` (hoặc có góc tiếp cận khác biệt rõ rệt nếu `CAUTION`), `Channel Gate` là `OK`, và tận dụng trực tiếp **Tag Kênh sạch (`channel_keywords`)**, **Tag Video sạch (`youtube_tags`)** và công thức tiêu đề mobile-safe (`<= 38` ký tự CJK) rút từ chính các đối thủ Nhật đang thắng trên SERP (tuyệt đối loại bỏ tên thương hiệu đối thủ và thẻ lệch thể loại như `ゆっくり解説`).

### Bước 4 — Sinh Skill Sản Xuất Tiếng Nhật (`scaffold-skill`)

Sau khi chốt `jp_audit.json`, đóng gói thành skill sản xuất riêng cho kênh Nhật (kèm file `.zip`):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scaffold-skill `
  --audit-json "D:\social-video-pipeline\runs\arbitrage\jp_audit.json" `
  --target-market ja `
  --skill-slug "[ten-ngach-jp-slug]" `
  --zip `
  --install-workspace-skill
```

---

## 2. Quy Chuẩn Đóng Gói YouTube Nhật Bản (`AGENTS.md`)

- **Tiêu đề (`title_options`):** Ưu tiên `32–45` ký tự tiếng Nhật (trần 100), dùng thẻ ngoặc vuông ở đầu hoặc cuối như `【地図でわかる】` / `【ゆっくり解説】` / `【歴史の謎】`, đặt câu hỏi nghịch lý `なぜ〜なのか？`.
- **Mô tả (`video_description`):** Tóm tắt giá trị trong 2 dòng đầu, kèm Chapters từ `00:00` (mỗi chương tối thiểu 10 giây), trích dẫn nguồn/miễn trừ trách nhiệm rõ ràng, và `3–5 hashtags` ở dòng cuối.
- **Ký tự cấm tuyệt đối:** Không dùng dấu ngoặc nhọn trong toàn bộ tiêu đề, mô tả và `youtube_tags` (dùng `→`, `≥`, `≤` thay thế); kiểm tra trực quan `thumbnail_16x9.jpg` bằng `read_file` trước khi xuất bản.
