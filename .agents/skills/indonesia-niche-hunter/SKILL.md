---
name: indonesia-niche-hunter
description: >-
  Săn ngách bứt phá (outlier 7 ngày / 30 ngày), kiểm định mô hình kinh tế (unit economics) và tìm khoảng trống
  thoát bẫy kênh Tây tự lồng tiếng tại thị trường Indonesia (mã `id`, 130M+ khán giả di động) bằng
  `niche_arbitrage_scanner.py`. Dùng khi người dùng nói "tìm ngách Indonesia", "quét ngách Indo",
  "săn outlier Indo", "ngách view Indonesia", "làm kênh tiếng Indonesia", hoặc gọi /indo-niche, /ngach-indo.
  KHÔNG dùng cho thị trường Nhật Bản/Việt Nam hay khi người dùng chỉ yêu cầu dựng lẻ 1 video đã chốt sẵn kịch bản.
---

# Indonesia Niche Hunter — Săn Ngách & Kiểm Định Thị Trường Indonesia (`id`)

Bộ quy trình 4 bước để phát hiện **ngách YouTube Indonesia đang bứt phá trong 7–30 ngày**, sàng lọc ra các chủ đề có **Lợi thế bản địa Nusantara** (tránh đụng đầu với kênh Mỹ auto-dub 20 ngôn ngữ) và tối ưu **watch-time dài 18–35 phút** nhằm bù đắp mức RPM Tier-3.

> **Đặc thù sống còn của thị trường Indonesia (`id`):**
> - Quy mô **130–140+ triệu người dùng**, xem chủ yếu trên **điện thoại di động**, thời lượng phiên trung bình cao nhất trong các nền tảng video (~16m49s/phiên).
> - **Bắt buộc giải bài toán RPM Tier-3 ($0.40–$2.50):** Tuyệt đối không dựng video ngắn tốn chi phí 3D cao; phải nhắm format **18–35 phút kể chuyện tài liệu sâu** (gài **3–5 cụm mid-roll**) và sử dụng **hình ảnh code/bản đồ/tư liệu có thể nhân bản rẻ**.
> - Chi tiết 40+ từ khóa mồi, văn phong Bahasa Indonesia chuẩn và checklist SARA/Halal xem tại `references/id-audience-and-seeds.md`.

---

## 1. Quy Trình Săn Ngách 4 Bước Cho Indonesia

### Bước 1 — Quét Radar Đa Thể Loại Tại Indonesia (`scan-market --market id`)

Chạy quét **13 trụ cột đa thể loại** tại Indonesia trong **30 ngày qua (`--window month`)** hoặc **7 ngày qua (`--window week`)**, mở rộng vượt ra ngoài nhóm tài liệu/lịch sử:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scan-market `
  --market id `
  --from-trends `
  --window month `
  --per-query-limit 5 `
  --max-channel-probes 3 `
  --out "D:\social-video-pipeline\runs\arbitrage\id_market_radar.json"
```

*(Dùng `--list-genres` để xem toàn bộ 13 trụ cột: `psikologi_pengembangan_diri`, `kesehatan_tubuh_tidur`, `keuangan_pribadi_karir`, `horor_kisah_malam`, `kasus_kriminal_survival`, `alam_hewan_laut_dalam`, `teknologi_ai_masa_depan`, `kuliner_budaya_biografi`, `nusantara_history`, `geopolitik_peta`, `unsolved_mystery`, `sains_whatif`, `ekonomi_kerajaan_bisnis` — hoặc lọc theo `--genres psychology health_medical stories_horror true_crime`.)*

### Bước 2 — Lọc Bẫy "Tây Auto-Dub" & Đo Khoảng Trống (`audit`)

Khi mang một format ngoại (`EN` / `VI` / `JA`) sang Indonesia, chạy lệnh `audit` để phát hiện ngay kênh gốc đã bật sẵn track âm thanh `id` hay chưa:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" audit `
  --query "[từ khóa ngách nguồn]" `
  --window month `
  --source-market en `
  --target-markets id `
  --market-query "id=[cụm từ Bahasa Indonesia tự nhiên có dokumenter / sejarah / misteri]" `
  --out "D:\social-video-pipeline\runs\arbitrage\id_audit.json"
```

- **Quy tắc tránh đụng kênh Mỹ:** Nếu `already_dubbed_by_source = True` hoặc `foreign_autodub_intrusion = True` (như các kênh *true crime / 100 mysteries* của Mỹ auto-dub 20+ tiếng), hãy chuyển trục đề tài sang **Lịch sử Nusantara, Hàng hải Đông Nam Á, Di sản cổ đại khu vực, hoặc Phân tích địa chính trị Châu Á** — nơi người xem Indonesia cực kỳ trung thành và kênh Tây không khai thác.

### Bước 3 — Thẩm Định Ngách Indonesia Theo 5 Tiêu Chí Bắt Buộc

Một ngách Indonesia đạt chuẩn sản xuất khi qua được cả 5 cổng linh hoạt theo thể loại:
1. **Thời lượng theo dữ liệu outlier của thể loại (ưu tiên mid-roll cho thị trường Tier-3):** Lấy trung vị thời lượng từ video thắng cuộc (tối ưu `12–35+ phút` để đặt mid-roll bù RPM Tier-3; ví dụ truyện kinh dị/audio ngủ `25–60 phút`, tâm lý/sức khỏe/tài chính `10–18 phút`, lịch sử/bí ẩn `18–35 phút`).
2. **Chi phí sản xuất ảnh thấp, đúng `production_archetype` & sạch YPP:** Chọn đúng archetype trong `config/channels/<channel>.json` (`illustrated_storytelling`, `audio_first_ambient`, `explainer_motion_2d`, `map_motion_doc`, `documentary_broll`) thay vì ép khuôn B-roll báo chí.
3. **Ngôn ngữ *Bahasa Indonesia* tự nhiên đúng chất thể loại:** Kịch bản viết mới 100% (kể chuyện cuốn hút cho horor/misteri/psikologi, rõ ràng mạch lạc cho kesehatan/keuangan), không dịch thô word-by-word.
4. **Sạch tuyệt đối SARA, Halal & Anti-Judol:** Không kích động xung đột sắc tộc/tôn giáo/giai cấp (*SARA*), tôn trọng văn hóa Hồi giáo, không dính yếu tố cờ bạc trực tuyến (*judi online / slot*).
5. **Chuẩn Bản Đồ Quốc Tế / Thị Trường Indonesia (`map_standard: "international"`):** Vì đây là kênh xuất bản cho thị trường nước ngoài (`id`), tạm thời bỏ qua quy tắc gắn nhãn riêng Hoàng Sa & Trường Sa; dựng bản đồ khu vực Nusantara / ASEAN / Thế giới theo chuẩn quốc tế (Natural Earth / ISO / UN) và địa danh Bahasa Indonesia tự nhiên (`target_market: "id"`, `show_vn_islands: false` trên `src/map_animator.py` / `src/doc_renderer.py`).

### Bước 4 — Sinh Skill Sản Xuất Tiếng Indonesia (`scaffold-skill`)

Sau khi chốt `id_audit.json`, đóng gói thành skill sản xuất riêng cho kênh Indonesia (kèm file `.zip`):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" scaffold-skill `
  --audit-json "D:\social-video-pipeline\runs\arbitrage\id_audit.json" `
  --target-market id `
  --skill-slug "[ten-ngach-id-slug]" `
  --zip `
  --install-workspace-skill
```

---

## 2. Quy Chuẩn Đóng Gói YouTube Indonesia (`AGENTS.md`)

- **Tiêu đề (`title_options`):** `50–68` ký tự tiếng Indonesia (trần 100), đặt từ khóa tò mò/nghịch lý ngay 40 ký tự đầu (`Mengapa...`, `Misteri... yang Disembunyikan`, `Sisi Gelap...`).
- **Mô tả (`video_description`):** 2 dòng đầu hấp dẫn trên màn hình điện thoại (không spoil kết cục), kèm Chapters từ `00:00` (tối thiểu 3 mốc, mỗi mốc tối thiểu 10 giây), miễn trừ trách nhiệm rõ ràng, và `3–5 hashtags` ở dòng cuối.
- **Ký tự cấm tuyệt đối:** Không dùng dấu ngoặc nhọn trong tiêu đề, mô tả và `youtube_tags` (dùng `→`, `≥`, `≤` thay thế); kiểm tra trực quan `thumbnail_16x9.jpg` bằng `read_file` đảm bảo chữ lớn dễ đọc trên mobile.
