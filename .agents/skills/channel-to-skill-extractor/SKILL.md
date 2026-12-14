---
name: channel-to-skill-extractor
description: >-
  Tìm kênh và thể loại video từ thị trường ngoại phù hợp với nhu cầu Nhật Bản (JA) / Indonesia (ID) rồi tự động
  bóc tách DNA kênh đối thủ (Winners vs Losers, WPM, độ dài câu, hook, nhịp cắt cảnh) thành bộ 2 Skill
  bản địa hóa hoàn chỉnh (`kichban-<slug>` + `tieu-de-thumb-<slug>` kèm file `.zip`) bằng `channel_skill_extractor.py`.
  Dùng khi người dùng nói "trích xuất skill từ kênh", "bóc tách kênh đối thủ thành skill", "học công thức kênh này",
  "train ngách từ link kênh", "tìm kênh ngoại hợp thị trường Nhật/Indo rồi trích xuất skill", hoặc gọi /extract-skill, /boc-kenh.
  KHÔNG dùng để reup thô video của kênh khác hay khi chỉ muốn dựng lẻ 1 tập cho kênh đã có sẵn skill.
---

# Channel-to-Skill Extractor — Tìm Kênh Ngoại Hợp Thị Trường & Bóc Tách Thành Bộ Đôi Skill

Quy trình 3 bước khép kín để biến **1 ngách hoặc 1 kênh YouTube đối thủ bất kỳ** (kể cả ở thị trường ngôn ngữ khác như Mỹ, Hàn, Tây Ban Nha) thành **Bộ Đôi Skill bản địa hóa an toàn YPP** (`kichban-<slug>` + `tieu-de-thumb-<slug>`).

---

## 1. Bước 1 — Săn Kênh & Thể Loại Ngoại Phù Hợp Nhật Bản (`ja`) / Indonesia (`id`)

Dùng lệnh `matchmake` của `niche_arbitrage_scanner.py` để quét các hành lang nội dung xuyên biên giới (`EN → JA`, `KO → JA`, `EN → ID`, `ES → ID`) dựa trên gu khán giả và lọc trùng auto-dub:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\niche_arbitrage_scanner.py" matchmake `
  --target-market ja `
  --window month `
  --per-query-limit 4 `
  --max-channel-probes 2 `
  --out "D:\social-video-pipeline\runs\arbitrage\matchmake_ja.json"
```

*(Thay `--target-market ja` bằng `id` để tìm hành lang cho Indonesia. Kiểm tra cột `Dubbed?` — ưu tiên kênh `No` chưa bị kênh gốc tự lồng tiếng sang ngôn ngữ đích.)*

---

## 2. Bước 2 — Bóc Tách DNA Kênh & Đa Phương Thức V2 (`channel_skill_extractor.py`)

Lấy URL kênh đối thủ vừa tìm được (hoặc một kênh bất kỳ người dùng gửi) chạy qua `channel_skill_extractor.py` (mặc định V2 bật sẵn `--extract-visuals` và `--extract-thumbnails`):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\channel_skill_extractor.py" `
  --channel-url "https://www.youtube.com/@handle" `
  --target-market ja `
  --slug "<ten-ngach-slug>" `
  --max-videos 20 `
  --top-transcripts 2 `
  --extract-visuals `
  --extract-thumbnails `
  --zip
```

*(Dùng `--no-visuals` hoặc `--no-thumbnails` nếu chỉ muốn quét nhanh metadata.)*

### Công cụ tự động làm gì bên dưới?
1. **Phân tách Winners vs Losers (`analyze_winners_vs_losers`):** Đo trung vị view, đối chứng thời lượng nhóm thắng vs nhóm thua, tính tỷ lệ nâng view (`duration_lift_ratio`) và rút trích từ khóa/ký hiệu xuất hiện lặp lại ở tiêu đề nhóm thắng.
2. **Lưu Full Transcript Có Mốc Thời Gian (`fetch_single_json3_transcript` + `save_transcript_artifacts`):** Chỉ tải duy nhất **1 track phụ đề gốc (`-orig` / `json3`)** chống chặn HTTP 429; đo `WPM`/`CPM`, độ dài câu, mật độ thoại, hook 45s đầu, đồng thời lưu toàn văn vào `transcripts/<vid>_timed.txt` (`[MM:SS] ...`) và `transcripts/<vid>.json` (kèm chapters & description).
3. **Bóc Tách Thị Giác & Thumbnail V2 (`extract_visual_contact_sheet` & `build_thumbnail_comparison_sheet`):** Tải 1 bản `<=480p` video Winner #1 để đo nhịp cắt (`cuts/min`), trích **16 khung hình thật dạng lưới 4x4** (`visual_contact_sheet_<vid>.jpg`) và ghép bảng đối chứng **3 Thumbnail Winner vs 3 Thumbnail Loser** (`thumbnail_winners_vs_losers.jpg`).
4. **Nạp Phân Tích Sâu Thực Chứng (`--from-report` + `--deep-analysis-json`):** Sau khi Agent đọc full `<vid>_timed.txt` và soi trực tiếp 2 file ảnh bằng `read_file`, ghi cấu trúc beat từng `[MM:SS]`, kỹ thuật giữ chân, bảng màu/đồ họa/nhịp cắt thật và công thức Thumbnail CTR vào `deep_analysis.json`, rồi chạy tái sinh:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\channel_skill_extractor.py" `
     --from-report "D:\social-video-pipeline\runs\skill_extractions\<slug>\channel_dna_report.json" `
     --deep-analysis-json "D:\social-video-pipeline\runs\skill_extractions\<slug>\deep_analysis.json" `
     --target-market ja --slug "<slug>" --zip --install-workspace-skills
   ```
5. **Xuất Bộ Đôi Skill + Báo Cáo Thực Chứng:**
   - `channel_dna_report.md`, `channel_dna_report.json`, `deep_analysis.json`
   - `kichban-<slug>/SKILL.md` + `references/cau-truc-va-motif.md` (+ `.zip`): Định mức từ chia đều các khối theo WPM thị trường đích, kèm mục bóc tách cấu trúc beat thực chứng + thiết kế thị giác & chuyển động ánh xạ vào công cụ local (`remotion/`, `src/editorial_graphics.py`, `src/doc_renderer.py`, `multi_source_broll`).
   - `tieu-de-thumb-<slug>/SKILL.md` + `references/du-lieu-doi-thu.md` (+ `.zip`): Script Python cắt 3 lát tiết kiệm token, công thức Thumbnail Winner-vs-Loser thật, mẫu mô tả có Chapters từ `00:00` và `youtube_tags` sạch tuyệt đối dấu ngoặc nhọn (`AGENTS.md`).

---

## 3. Bước 3 — Nghiệm Thu & Nạp Vào Workspace (Khi Cần)

1. Mở đọc `channel_dna_report.md` và 2 file `SKILL.md` sinh ra để kiểm tra tính khớp với gu khán giả `ja` hoặc `id`.
2. Nếu muốn nạp thẳng 2 skill mới vào `.agents\skills\`, thêm cờ `--install-workspace-skills` khi chạy `channel_skill_extractor.py`.
3. Tham khảo danh sách repo mã nguồn mở chuyên bóc tách video/kênh (đã kiểm định bảo mật) tại `docs\skill_extraction_guide_and_repos.md`.
