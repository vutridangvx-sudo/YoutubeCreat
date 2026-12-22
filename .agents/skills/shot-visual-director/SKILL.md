---
name: shot-visual-director
description: >-
  Đạo diễn hình ảnh và khớp khung hình–lời dẫn cho toàn bộ kênh tại D:\social-video-pipeline:
  tách kịch bản thành shot (`shot_asset_hunter.py`), săn và lập chỉ mục B-roll (`shot_indexer.py`),
  soi `contact_sheet` chọn mốc cắt sạch, khóa `spoken_anchor` và chạy kiểm toán mù 3-frame
  (`render-verify-sheet --blind` + Subagent `research`) trước khi dựng MP4.
---

# Đạo Diễn Hình Ảnh & Khớp Khung Hình–Lời Dẫn (`shot-visual-director`)

Bảo đảm **100% khung hình khớp câu lời dẫn tại đúng mili-giây phát sóng**, điểm cắt sạch không nhảy cảnh lạ và đúng bối cảnh quốc gia của kênh.

Đọc [`references/multi-market-and-shot-grammar.md`](./references/multi-market-and-shot-grammar.md) trước khi đặt truy vấn săn B-roll hoặc chấm `Blind 3-Frame QA` để áp dụng đúng:
- Quy tắc `Global-Context First` & 3 chế độ địa lý `beat_geography` (`vi`, `ja`, `pl`, `de`, `id` — cặp truy vấn song ngữ bản địa + nhân chủng học).
- Ma trận tỷ lệ chất liệu theo `production_archetype` & 4 vai trò `visual_grammar_role` (`literal_broll`, `broll_plus_hud`, `progressive_map`, `concept_visual`).
- Danh mục 4 nhóm lỗi đánh `FAIL` bắt buộc trên `blind_verify_sheet_*.jpg`.

---

## Các Chốt Chặn Kỹ Thuật Cứng (`src/visual_matcher.py` & `src/project_isolation.py`)

1. **Video-First & Biểu đồ nổi RGBA:** Kênh Video-First ưu tiên B-roll quay thật (`≥ 50%–75%` tùy kênh, ảnh tĩnh HD `≥ 1080px` tối đa `≤ 9%–12%`, `0` ảnh tĩnh trong `0–15s` đầu). Trừ bản đồ `map_zoom` và kênh `explainer_motion_2d`, mọi biểu đồ dữ liệu bắt buộc đặt nổi RGBA trên video thật (`source_video_path` + `kinetic_overlay` với `"theme": "transparent_overlay"`, `"bg_blur": true` khi nền rối) — không tách thành slide nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`).
2. **Zero Mid-Sentence Anchor:** `spoken_anchor` (4–8 từ) phải mở đầu đúng đầu câu hoặc đầu vế ý mới.
3. **Zero Duplicate Slice & Zero A-B-A Ping-Pong:** Cấm 2 shot trong cùng tập chồng lấn `[start, end]` trên cùng file nguồn; cấm cắt vụn 2–3 nguồn nhảy qua lại `A → B → A → B` (`> 6` lần/tập bị chặn cứng). Giữ nhịp thân bài ổn định `5.0–8.5s/shot` (trung bình tập `≥ 4.5s/shot`, tỷ lệ shot `< 3s` không quá `45%`) kèm `smooth_xfade`.
4. **No Forced Source Reuse, Object-Match & Anti-Lazy-Drone:** Cấm dùng flycam đô thị chung chung (`> 40%` B-roll thật) hoặc nội thất biệt thự xa hoa kiểu Mỹ để lấp chỗ cho chủ đề ví tiền bình dân/cửa hàng/hóa đơn (`コンビニ`, `冷凍弁当`, `請求書`, `faktura`, `rachunek za prąd`, `Stromrechnung` bắt buộc hiện đúng vật thể thật/hóa đơn/bảng tính). Khi chấm `Blind 3-Frame QA`, bắt buộc đọc kỹ chữ trên biển hiệu/tên nhà ga/địa danh trong khung hình để đánh `FAIL` ngay nếu lệch tuyến hoặc sai địa điểm (ví dụ bài hạ ngầm ga `Shibuya` nhưng lọt biển ga `Senkawa`). Loại bỏ clip rung (`is_shaky`), mờ (`is_blurry`), chữ cháy sẵn hoặc crop quá sâu (`< 0.78w` hoặc `< 0.75h`).
5. **Cách ly nguồn tập (`src/project_isolation.py`):** Mọi B-roll/ảnh phải tải mới vào `<episode_root>\sources\` của chính tập đó; cấm trỏ sang `runs\` của tập/dự án khác.
6. **Khóa `required_objects` & `blind_qa_verdict.json`:** Mỗi shot khai báo `required_objects: ["..."]`; `src/video_builder.py` chặn dựng MP4 nếu thiếu `verify_sheets/blind_qa_verdict.json`, lệch `plan_shots_hash`, thiếu shot hoặc còn bất kỳ shot nào `"verdict": "FAIL"`.

---

## Quy Trình Thực Thi 5 Bước

### Bước 1 — Tách Kịch Bản Thành Nhịp Hình Cấp Câu (`decompose`)
- **Nhịp mở đầu `0–30s`:** Nhóm Video-First siết `2.0–3.5s/shot` (Short `9:16` siết `1.5–2.5s/shot` trong `0–10s`), `0` ảnh tĩnh / slide chữ trong `0–15s`, shot #1 (`0–3s`) khớp ngay Tiêu đề & Thumbnail, có ít nhất 1 điểm nhấn thị giác trong `0–20s`. Nhóm Đồ họa/Trầm lắng mở bằng chuyển động mượt ấn tượng (`visual awe`).
- **Nhịp phần thân (`0:30 → hết`):** `long_16x9` giữ `5.0–8.5s/shot` (`0.30s` cross-dissolve, `0.42s` `fadeblack` khi đổi chương); Short `9:16` giữ `2.0–3.5s/shot`.

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_asset_hunter.py" `
  --channel <channel_id> decompose `
  --plan "<run_dir>\script_draft.json" `
  --max-beat-sec 5.5 `
  --out "<run_dir>\shot_sheet.json"
```
Rà từng `beat`: gán đúng `recommended_asset_type` (`video_broll`, `video_with_overlay`, `map_zoom`, `chart_card` dạng `transparent_overlay`, hoặc `archival_photo` `< 2000`) và vật thể bắt buộc khớp `spoken_anchor`.

### Bước 2 — Săn & Tải Tư Liệu Đa Nguồn Theo Từng Shot (`hunt-shots` + `media_ingest.py`)
```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_asset_hunter.py" `
  --channel <channel_id> hunt-shots `
  --shot-sheet "<run_dir>\shot_sheet.json" `
  --per-shot 3 `
  --out "<run_dir>\shot_candidates.json"
```
*(Thêm `--cc-only` cho kênh quốc tế ưu tiên giấy phép mở; tự mở rộng Pexels/Pixabay nếu có API key trong `.env`).*

- Tải video B-roll vào kho riêng của tập (thêm `--index-shots` để lập chỉ mục ngay):
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\media_ingest.py" `
    --input "<video_url>" --run-dir "<episode_root>\sources" --slot source_01 --index-shots
  ```
- Chỉ khi hoàn toàn không có video thật (hoặc tư liệu `< 2000`), tải ảnh sắc nét `≥ 1080px` gắn `source_image_path` + `camera_motion`:
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_asset_hunter.py" `
    ingest-photo --url "<image_url>" --run-dir "<episode_root>\sources" --slot source_photo_01 `
    --title "<mô tả ảnh>" --license "<Public Domain / CC BY-SA 4.0>" --credit "<tác giả/nguồn>" --min-width 1080
  ```

### Bước 3 — Khớp Ngữ Nghĩa Tự Động (`shot_indexer.py`) & Soi Sạch Điểm Cắt (`contact_sheet`)
1. Tách shot nguyên tử bằng SigLIP 2 ONNX + `PySceneDetect` + OpenCV và lấy Top 5 ứng viên:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_indexer.py" `
     index-sources --sources-dir "<episode_root>\sources"

   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_indexer.py" `
     match-plan --plan "<run_dir>\shot_sheet.json" `
     --sources-dir "<episode_root>\sources" `
     --out "<run_dir>\shot_matches.json" `
     --top-k 5 --render-sheets
   ```
2. Dùng `read_file` duyệt `<run_dir>\candidate_sheets\matches_p*.jpg` (chú ý cờ `[TH]`, `[SUB]`, `[STATIC]`, `[USED]`), toàn bộ trang `sources\<slot>\shot_grid\contact_sheet*.jpg` và `grid_index.json["detected_scenes"]`.
3. Chọn `[start, end]` nằm trọn trong **1 cảnh đơn nhất** (không cắt đè điểm chuyển cảnh gốc). Với đoạn nghi ngờ mép cắt, xuất strip 3 frame kiểm tra trước:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\visual_matcher.py" inspect-window `
     --video "<episode_root>\sources\source_01\raw_video.mp4" `
     --start 28.0 --end 34.0 `
     --out "<run_dir>\_inspect_tmp\s01_shot07.jpg"
   ```
4. **Chia cụm Subagent cho tập dài (`> 25 shots`):** Chia thành các cụm `4–6 scenes` giao Subagent gán nguồn + soi `contact_sheet` + khóa `spoken_anchor`, rồi ghép thành `script_plan.json` (bản đồ kênh `vi` bắt buộc dùng `map_zoom` / `doc_renderer` có Hoàng Sa & Trường Sa).

### Bước 4 — Cổng Chặn Kỹ Thuật Pre-Render (`audit-scenes` + `audit-plan`)
```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\visual_matcher.py" audit-scenes `
  --plan "<run_dir>\script_plan.json" --strict-cuts --strict-exit

& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\compliance_guard.py" `
  --channel <channel_id> audit-plan --plan "<run_dir>\script_plan.json" --strict-exit
```
Xử lý sạch `0` lỗi: `SHOT ANCHOR OVERRUN` (chia shot/chỉnh anchor), `CẮT ĐÈ NHIỀU CẢNH` (co `[start, end]` về 1 cảnh đơn), `KHOẢNG MÙ CHƯA SOI` (`inspect-shots --max-frames 96` hoặc `inspect-window`).

### Bước 5 — Cổng Kiểm Toán Mù Độc Lập (`Blind 3-Frame QA`)
```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\visual_matcher.py" render-verify-sheet `
  --plan "<run_dir>\script_plan.json" `
  --out-dir "<run_dir>\verify_sheets" `
  --blind
```
*(Hoặc chạy gộp cả 4 cổng qua `studio_pipeline.py gate-plan --channel <channel_id> --plan "<run_dir>\script_plan.json"`).*

- Giao một **Subagent `research` độc lập** (không tham gia soạn `script_plan.json`) đọc `100%` các trang `verify_sheets\blind_verify_sheet_*.jpg` bằng `read_file`, đối chiếu dải `START | MID | END` + `MARKET` với `Voice` theo 4 nhóm lỗi tại [`references/multi-market-and-shot-grammar.md`](./references/multi-market-and-shot-grammar.md), và ghi `verify_sheets\blind_qa_verdict.json`:
  ```json
  {
    "plan_shots_hash": "<16-char hash từ blind_verify_manifest.json>",
    "reviewer": "research_subagent_blind_qa",
    "shots": [
      {"shot_num": 1, "scene_id": "scene_01", "verdict": "PASS", "reason": "..."}
    ]
  }
  ```
- Thay mọi shot `FAIL`, render lại `--blind` và chấm lại tới khi đạt **100% PASS** mới chạy `video_builder.py`. Sau khi xuất MP4, xác nhận `"overrun_shots.count": 0` trong `build_result.json`.
