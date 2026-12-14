---
name: shot-visual-director
description: >-
  Skill Đạo diễn Hình ảnh & Khớp Khung Hình–Lời Dẫn chuyên trách cho toàn bộ các kênh tại
  D:\social-video-pipeline (`goc_nhin_vu`, `map_keizai_jp`, `tech_decode`, `conflict_osint` và mọi kênh mới).
  Bắt buộc kích hoạt ở mọi tác vụ bóc kịch bản ra từng shot, săn B-roll video & ảnh tư liệu theo từng câu thoại
  (`shot_asset_hunter.py`), soi contact_sheet đa trang / inspect-window chọn mốc giây sạch điểm cắt,
  khóa `spoken_anchor` chống trôi lời dẫn, và chạy Cổng Kiểm Toán Mù Độc Lập (`render-verify-sheet --blind` +
  Subagent `research`) trước khi dựng MP4. Dùng khi săn video/ảnh cho kịch bản, ghép `script_plan.json`,
  hoặc sửa lỗi hình không khớp lời dẫn.
---

# Đạo Diễn Hình Ảnh & Khớp Khung Hình–Lời Dẫn (`shot-visual-director`)

Mục tiêu duy nhất của Skill này là bảo đảm **100% khung hình nhìn thấy trên màn hình khớp tuyệt đối với câu lời dẫn đang phát tại đúng mili-giây đó** — chấm dứt hoàn toàn tình trạng *"thoại nói nhà hàng/hóa đơn nhưng hình chiếu châm xì gà/ghế công viên"* hoặc *"cắt ngang jump-cut sang cảnh lạ"*.

---

## Nguyên Tắc Toàn Cục & Video-First (Cấm Chọn Cảnh Máy Móc Theo Từng Chữ)

1. **Global-Context First (Hiểu Kịch Bản Tổng Thể Trước Khi Chọn Cảnh):** Mọi shot B-roll và câu truy vấn tìm kiếm **bắt buộc phải bám theo chủ đề và thế giới thực của toàn tập** (`topic` / `title` / bối cảnh chính), tuyệt đối không dịch máy móc từng từ riêng lẻ:
   - *Ví dụ thực tế:* Trong tập về **nhà hàng sao Michelin**, cụm *"tấm biển kim loại màu đỏ"* bắt buộc phải là **tấm biển sao Michelin đỏ thực tế** (`MICHELIN Guide` plaque), **CẤM** minh họa thành biển ngôi sao 5 cánh giống cờ Việt Nam; cụm *"điện thoại đặt bàn trên quầy lễ tân"* phải là **cảnh quầy lễ tân / nhân viên nhà hàng** đang vận hành, **CẤM** lấy clip tĩnh điện thoại quay số đặt trên nền tường trắng vô hồn.
2. **Video-First Over Images/Slides & Strict Image Quality (Hạn Chế Ảnh Tĩnh & Cấm Ảnh Kém Chất Lượng):**
   - Kênh `editorial_commentary` như `goc_nhin_vu` yêu cầu **`>= 75%` B-roll video quay thật**, **hạn chế tối đa ảnh tĩnh** (`<= 9%`, `max_consecutive_static_shots: 1`, `0` ảnh tĩnh trong `0–15s` đầu). Luôn ưu tiên săn thêm clip video thật thay vì dùng ảnh tĩnh để vá chỗ trống.
   - **Cấm tuyệt đối ảnh kém chất lượng:** Không ghép ảnh tĩnh (`source_image_path`) hoặc cắt video bị mờ/out-of-focus, vỡ hạt (pixelated), nhiễu nén JPEG nặng, độ phân giải thấp phóng to (`< 1080px` cạnh dài), ảnh chụp màn hình/thumbnail bị cắt méo vào video; loại bỏ cả các clip video bị "đứng hình" (`START | MID | END` gần như không chuyển động).
   - **Biểu đồ chỉ ở dạng nổi trên video thật (`Video-Backed Overlay Only`):** Mọi biểu đồ dữ liệu và thẻ số liệu trên kênh Video-First **chỉ được đặt ở dạng nổi RGBA** qua `kinetic_overlay` (`"theme": "transparent_overlay"`, kèm `"bg_blur": true` nếu nền rối) trực tiếp trên `source_video_path` quay thật — **KHÔNG tách riêng** thành shot slide biểu đồ nền đặc (`source_gfx_*.mp4` / `synthetic_card: true`).
3. **Cổng Khớp Bối Cảnh Quốc Gia & Nhân Chủng Học Đa Thị Trường (`Multi-Market Cultural & Demographic Grounding` — Bắt Buộc Cho `vi`, `ja`, `pl`, `id`):**
   - **Tách bạch 3 chế độ địa lý theo từng nhịp câu (`beat_geography` trong `shot_asset_hunter.py`):**
     1. **Câu/Tập Nội Địa Theo `target_market` Của Kênh (`vi` = Việt Nam, `ja` = Nhật Bản, `pl` = Ba Lan, `id` = Indonesia — không nêu tên nước khác):**
        - **Săn B-roll:** Bắt buộc dùng **cặp truy vấn song ngữ bản địa** (1 truy vấn bằng ngôn ngữ bản địa Tiếng Việt / 日本語 / Polski / Bahasa Indonesia + 1 truy vấn tiếng Anh gắn tên nước `Vietnam` / `Japan` / `Poland` / `Indonesia`). **CẤM** gõ query tiếng Anh chung chung kiểu `"university graduation b-roll"` hay `"factory worker b-roll"` kéo về toàn cảnh Mỹ/Âu/Ấn lệch hẳn quốc gia đang nói!
        - **Quy chuẩn hình ảnh theo từng thị trường:**
          - **`vi` (Việt Nam):** Khi có mặt người, đám đông, trường học, đường phố, biển hiệu → bắt buộc là bối cảnh Việt Nam (hoặc Đông Á tương đồng không lộ chữ Trung/Hàn/Nhật cho cảnh trung tính; cận cảnh bàn tay/máy móc/màn hình code trung tính dùng được). **CẤM** dùng đám đông phương Tây/Nam Á, lễ phục/băng rôn trường Mỹ, biển quảng cáo ngoại cho câu chuyện nội địa Việt Nam.
          - **`ja` (Nhật Bản — `hokai_keizai_jp`, `map_keizai_jp`):** Bắt buộc bối cảnh/nhân sự/phố xá Nhật Bản (`東京`, `丸の内`, nhà máy/công ty Nhật); **CẤM** lấy nhầm đường phố biển hiệu chữ Hán giản thể (Trung Quốc), Hàn Quốc, hoặc văn phòng Tây phương có cờ/chữ Mỹ khi đang nói về doanh nghiệp và xã hội Nhật Bản.
          - **`pl` (Ba Lan — `mapa_ekonomii_pl`):** Bắt buộc bối cảnh Ba Lan / Trung Âu (`Warszawa`, `Polska`, kiến trúc/nhân sự châu Âu); **CẤM** lọt cảnh xe buýt vàng Mỹ, tiền USD rải bàn (trừ câu nói về USD), hoặc đường phố/nhân sự châu Á khi đang nói kinh tế nội địa Ba Lan.
        - **Prompt sinh ảnh nền (`image-generator` cho Thumbnail / `concept_visual`):** Khi có nhân vật con người trong chủ đề nội địa, **bắt buộc ghi rõ quốc tịch/nhân chủng học & bối cảnh** (`Vietnamese technician in a Vietnam workshop`, `Japanese salaryman in Tokyo office`, `Polish engineer in a modern Polish plant`) — tuyệt đối không viết chung chung `"a technician"` để AI tự vẽ mặc định người phương Tây.
        - **Không tái sử dụng mù kho `sources\` cũ khi đổi trọng tâm địa lý:** Nếu kịch bản viết lại từ chủ đề quốc tế (vd: MIT Mỹ) sang nội địa (vd: Việt Nam), phải lọc bỏ các clip ngoại cũ khỏi `script_plan.json` và săn nguồn bản địa mới.
     2. **Câu Nhắc Đích Danh Quốc Gia Khác** *(vd: kênh `ja`/`pl`/`vi` nhưng câu đó đang phân tích `Đức / Germany / ドイツ / Niemcy`, `Mỹ / MIT / 米国`, `Trung Quốc`, `Eo biển Malacca`)* → Khớp đúng quốc gia được nêu tên trong câu thoại đó (không ép hình nội địa của kênh đè lên câu chuyện nước ngoài).
     3. **Chủ Đề Phi Địa Lý / Vũ Trụ / Khoa Học Thuần Túy** *(vd: `kosmos_nauka_pl` nói về hố đen, thiên hà, NASA/ESA/Hubble, hoặc cận cảnh linh kiện/server rack không có người)* → Giữ nguyên tư liệu khoa học/kỹ thuật chuẩn quốc tế.
   - **Khóa Cứng Tại Cổng Kiểm Toán Mù (`Blind 3-Frame QA`):** Khi giao Subagent `research` chấm `blind_verify_sheet_*.jpg`, bắt buộc yêu cầu kiểm tra dòng `MARKET: <VI|JA|PL|ID>` trên đầu tờ phiếu: bất kỳ shot nào đang nói chuyện nội địa mà lộ gương mặt/đám đông/biển hiệu lệch hẳn quốc gia mục tiêu đều phải đánh **`"verdict": "FAIL"`** để thay nguồn bản địa.

## Nguyên Tắc Chọn Chất Liệu Theo `production_archetype` Của Từng Kênh

Mọi tỷ lệ B-roll quay thật, ảnh tĩnh và đồ họa được đọc từ `compliance_policy.production_archetype` trong `config/channels/<channel_id>.json` (`graphics_guard.py`) — **không áp cứng một khuôn cho mọi kênh**:
- **Nhóm Video-First (`editorial_commentary` như `goc_nhin_vu`, `documentary_broll`, `map_motion_doc`):**
  1. **Ưu tiên 1 — Video B-roll quay thật (`>= 50%–75%` tùy cấu hình kênh):** Với câu có 1–2 con số nổi bật (`video_with_overlay`), phủ `kinetic_overlay` trong suốt (`spec_counter`, `reticle_stat`, `versus_split` — **cấm `unit_grid`**) trực tiếp lên video thật.
  2. **Ưu tiên 2 — Bản đồ `map_zoom` / Biểu đồ nổi trên video thật (`3.5–5.5s/cảnh` — đúng `Chart-vs-Video Meaningfulness Gate`):** Chỉ tách cảnh toàn khung cho **bản đồ địa lý (`map_zoom`)**; còn mọi biểu đồ dữ liệu (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`, `versus_split`, `spec_counter`, `reticle_stat`) chuẩn *Strict Chart Grammar* (so sánh `>= 2` đại lượng **cùng đơn vị** thực chứng, tỷ trọng `100%`, hoặc xu hướng `>= 3` điểm) **chỉ được ở dạng nổi trực tiếp trên video thật** (`source_video_path` + `kinetic_overlay` với `"theme": "transparent_overlay"`, kèm `"bg_blur": true` khi cần) — **KHÔNG tách thành shot biểu đồ nền đặc độc lập** và **cấm tuyệt đối** vẽ biểu đồ/ô tiến độ trang trí cho 1 con số đơn lẻ.
  3. **Phương án bất khả kháng — Ảnh tĩnh (`source_image_path`, hạn chế tối đa `<= 9%–12%`):** Chỉ dùng cho tư liệu lịch sử sâu (`< 2000`) khi hoàn toàn không có video thật hoặc ẩn dụ không quay được; **bắt buộc ảnh sắc nét HD (`>= 1080px`, cấm mờ/vỡ hạt/chụp màn hình chất lượng thấp)**, luôn gắn `camera_motion` và không xếp quá `max_consecutive_static_shots` (`1–2`) shot liền nhau.
- **Nhóm Đồ Họa / Minh Họa (`explainer_motion_2d` như `kosmos_nauka_pl`, `illustrated_storytelling`, `audio_first_ambient`):**
  - Áp dụng đúng ngưỡng `min_real_broll_ratio` (`0.0–0.25`), `max_static_image_ratio` (`<= 0.35–1.0`) và `max_consecutive_static_shots` trong JSON riêng của kênh, vẫn bắt buộc khóa `spoken_anchor`, soi `contact_sheet*.jpg` và kiểm toán mù 3-frame.

## Chuẩn Dựng Khớp Hình–Thoại Học Từ `@PSMH1437` × `@battlecry.khampha`

Tuyệt đối **KHÔNG** săn 1–2 video chung theo chủ đề rộng rồi cắt lặp lại cho các câu thoại khác nghĩa (ví dụ thoại nói *"điện thoại reo / sổ sách kế toán / xe tải gắn động cơ phản lực"* mà chiếu đầu bếp thái rau). Mọi nhịp thoại (`beat`) phải phân loại rõ vào **4 vai trò hình ảnh (`visual_grammar_role`)**:
1. **`literal_broll` (Khớp vật thể & hành động 100% — `@PSMH1437`):** Câu thoại nhắc vật thể/nhân vật/hành động cụ thể → săn đúng clip quay thật chứa **chính vật thể đó** (`required_objects`).
2. **`broll_plus_hud` (B-roll thật + Thẻ số liệu/trích dẫn bán trong suốt góc phải — `@PSMH1437`):** Câu có 1–2 con số hoặc trích dẫn nổi bật → giữ video thật làm nền và bật `kinetic_overlay` (`spec_counter`, `reticle_stat`, `versus_split`, `dossier_highlight`) khớp đúng mili-giây đọc số liệu.
3. **`progressive_map` (Bản đồ diễn tiến liên tục theo chuỗi địa danh — `@battlecry.khampha`):** Khi lời bình liệt kê nhiều địa danh/vùng liên tiếp → dùng 1 bản đồ liên tục bật sáng lần lượt từng vùng khớp nhịp đọc.
4. **`concept_visual` (Ảnh minh họa ẩn dụ / bối cảnh đặc thù):** Khi câu thoại dùng **ẩn dụ trừu tượng** (*"xe chở hàng gắn động cơ phản lực"*, *"bánh răng ngầm sau tấm huy chương"*) hoặc cảnh khó có trên B-roll sạch → dùng ảnh minh họa đúng vật thể (`source_image_path` + `camera_motion`, 0 chữ AI) thay vì nhét bừa B-roll lệch nghĩa.

**3 Luật Chặn Kỹ Thuật Mới Trong `visual_matcher.py`:**
- **Zero Mid-Sentence Anchor:** `spoken_anchor` phải bắt đầu đúng đầu câu hoặc đầu vế ý mới (cấm cắt kiểu `"vuông. Điện thoại..."`).
- **Zero Duplicate Slice & Zero A-B-A Ping-Pong Thrash (Cấm làm tắt xen kẽ 2 nguồn qua lại):** Cấm 2 shot khác nhau trong cùng 1 tập dùng chồng lấn `[start, end]` của cùng 1 file video nguồn, và **CẤM TUYỆT ĐỐI** cắt vụn 2–3 nguồn video rồi nhảy qua lại `A → B → A → B` liên tục (`> 6` lần/tập bị `visual_matcher.py` chặn cứng). Thay vì cắt vụn 2s/shot qua lại gây chóng mặt, hãy giữ 1 góc máy ổn định **`5.0–8.5s`** cho trọn 1–2 câu cùng mạch rồi chuyển mượt (`smooth_xfade`) sang 1 nguồn quay mới hoàn toàn.
- **No Forced Source Reuse on Specific Objects:** Cấm ép 1–2 video nguồn sẵn có phải gánh vật thể, biển hiệu hoặc cảm xúc đặc tả không xuất hiện trong clip (ví dụ ép cảnh đầu bếp ngồi họp làm cảnh chúc mừng hay ép cảnh nhào bột/bát nhựa vào câu thoại nói về hợp đồng, phá sản hay rào cản rút lui). Khi thiếu B-roll khớp trực diện vật thể, **bắt buộc chuyển sang đồ họa biên tập `tactile_doc_dark` (`bar_chart`, `versus_split`, `flow_chain`, `dossier_highlight`)** hoặc săn nguồn quay gimbal/tripod sạch riêng — **tuyệt đối cấm fallback cơ học theo quota**.
- **Anti-Shake, Anti-Blur & Anti-Deep-Crop Gate:** Loại bỏ ngay các vlog đi bộ cầm tay rung lắc (`is_shaky`), clip mờ (`is_blurry`), hoặc crop sâu (`crop < 0.78w` hoặc `< 0.75h` bị `audit-scenes` chặn cứng) để giấu chữ công thức/watermark. Khi chấm Blind 3-Frame QA, **CẤM** nới lỏng cho *"neutral cooking/walking B-roll"* trên các câu thoại tài chính/hợp đồng không liên quan.
- **`required_objects` + `blind_qa_verdict.json`:** Khai báo `required_objects: ["..."]` cho từng shot; mọi shot bị đánh `"verdict": "FAIL"` hoặc thiếu/lệch `plan_shots_hash` trong `verify_sheets/blind_qa_verdict.json` sẽ bị `audit-scenes` và `video_builder.py` chặn cứng cho đến khi thay đúng cảnh và chấm lại.

---

## Quy Trình Bắt Buộc 5 Bước Cho Mọi Kênh

### Bước 1 — Bóc Kịch Bản Thành Bảng Nhịp Hình Cấp Câu (`shot_asset_hunter.py decompose`)

Nguyên tắc vàng về nhịp cắt tài liệu êm mắt (`long_16x9`): **Phần thân (`0:30 → hết`) giữ nhịp ổn định `5.0–8.5s/shot`** (trung bình cả tập `>= 4.5s/shot`, tỷ lệ shot `< 3s` không quá `45%` — vi phạm bị `visual_matcher.py` chặn cứng), kết hợp chuyển cảnh mượt `smooth_xfade` (`0.30s` cross-dissolve giữa các shot, `0.42s` `fadeblack` khi đổi chương). Chỉ siết nhịp nhanh hơn ở **30 giây Hook đầu (`3.0–4.5s/shot`)** và định dạng **Short `9:16` (`2.0–3.5s/shot`)**.

**Luật Nhịp Hình 30 Giây Đầu (`0–30s` Opening Visual Hook):**
- **Với nhóm Video-First (`editorial_commentary`, `documentary_broll`, `map_motion_doc`):**
  - Siết nhịp cắt `0–30s` nhanh hơn phần thân: **`2.0–3.5s/shot`** (tối thiểu ~8–10 shot sạch điểm cắt trong 30 giây đầu; với Short `9:16` siết chặt `1.5–2.5s/shot` trong `0–10s` đầu).
  - **0 ảnh tĩnh** (`source_image_path`) và **0 slide tường chữ** trong `0–15s` đầu; shot #1 (`0–3s`) phải xác nhận ngay hình ảnh chủ thể/bối cảnh khớp Tiêu đề & Thumbnail.
  - Bố trí tối thiểu **1 điểm nhấn thị giác** (`kinetic_overlay` con số, `map_zoom`, hoặc B-roll chuyển động giàu chi tiết) trong `0–20s`.
- **Với nhóm Đồ họa / Trầm lắng (`explainer_motion_2d`, `illustrated_storytelling`, `audio_first_ambient`):**
  - Không ép cắt giật nhanh làm hỏng nhịp kênh, nhưng shot mở đầu (`0–30s`) phải có hình ảnh/motion ấn tượng (`visual awe`) kèm chuyển động mượt rõ ràng khớp câu dẫn, tránh khung nền trống hoặc đứng hình dài.

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_asset_hunter.py" `
  --channel <channel_id> decompose `
  --plan "<run_dir>\script_draft.json" `
  --max-beat-sec 5.5 `
  --out "<run_dir>\shot_sheet.json"
```

- Kiểm tra từng `beat` trong `shot_sheet.json`:
  - `recommended_asset_type`:
    - `video_broll`: hành động vật lý, hiện trường, nhà xưởng, đời sống.
    - `video_with_overlay`: video B-roll quay thật phủ thêm `kinetic_overlay` trong suốt cho câu có 1–2 số liệu nổi bật.
    - `map_zoom`: vị trí địa lý, eo biển, biên giới, tuyến hàng hải (tuân thủ quy tắc bản đồ theo `target_market` của kênh).
    - `chart_card`: đối chiếu `>= 2` con số cùng đơn vị, tỷ trọng `100%` hoặc chuỗi xu hướng `>= 3` điểm — **chỉ dùng ở dạng biểu đồ nổi bán trong suốt trực tiếp trên video thật** (`source_video_path` + `kinetic_overlay` với `"theme": "transparent_overlay"`, kèm `"bg_blur": true` khi cần, hiển thị ngắn `3.5–5.5s`), **không tách riêng thành clip biểu đồ nền đặc**.
    - `archival_photo`: hạn chế tối đa; chỉ dùng cho bối cảnh lịch sử sâu (`< 2000`) khi hoàn toàn không có video thật và ảnh phải sắc nét (`>= 1080px`).
  - Mỗi beat phải xác định rõ **vật thể bắt buộc nhìn thấy** khớp `spoken_text` và `spoken_anchor`.

---

### Bước 2 — Săn Đa Nguồn Theo Từng Shot (`shot_asset_hunter.py hunt-shots` + `media_ingest.py` + `ingest-photo` dự phòng)

Thay vì săn 1–2 video chung chung cho cả đoạn dài, săn trực tiếp **video B-roll trước** theo truy vấn của từng nhịp câu:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_asset_hunter.py" `
  --channel <channel_id> hunt-shots `
  --shot-sheet "<run_dir>\shot_sheet.json" `
  --per-shot 3 `
  --out "<run_dir>\shot_candidates.json"
```
*(Mặc định `hunt-shots` chỉ săn video trước; chỉ tự tìm ảnh cho beat `archival_photo` hoặc khi không có ứng viên video nào, trừ khi truyền `--include-photos`. Với kênh quốc tế cần ưu tiên giấy phép mở như `map_keizai_jp`, thêm `--cc-only`. Nếu có `PEXELS_API_KEY` / `PIXABAY_API_KEY` trong `.env` hoặc biến môi trường, tool tự mở rộng thêm nguồn video/ảnh HD sạch).*

- **Hạn chế tối đa ảnh tĩnh — Chỉ khi `video_candidates` hoàn toàn không có cảnh đúng (hoặc bối cảnh lịch sử sâu `< 2000`)** -> mới dùng ảnh tư liệu sắc nét độ phân giải cao (`>= 1080px`, ưu tiên `>= 1280px`; **loại bỏ ngay ảnh mờ, vỡ hạt, nén nát, ảnh chụp màn hình**) qua `ingest-photo` để gắn `"source_image_path"` + `"camera_motion"` (vẫn giữ tổng ảnh tĩnh ở mức thấp nhất `<= 9%–12%` toàn video, ưu tiên săn thêm B-roll video thay vì vá bằng ảnh tĩnh):
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_asset_hunter.py" `
    ingest-photo --url "<image_url>" --run-dir "<episode_root>\sources" --slot source_photo_01 `
    --title "<mô tả ảnh>" --license "<Public Domain / CC BY-SA 4.0>" --credit "<tác giả/nguồn>" --min-width 1080
  ```
- **Tải video B-roll vào kho riêng của tập:**
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\media_ingest.py" `
    --input "<video_url>" --run-dir "<episode_root>\sources" --slot source_01
  ```
  *(Mọi nguồn đều tự động chạy tường lửa `project_isolation.py`: cấm tuyệt đối chép hoặc trỏ sang `runs\` của tập khác).*

---

### Bước 3A — Lập Chỉ Mục & Tự Khớp Khung Hình Ngữ Nghĩa (`shot_indexer.py`)

Trước khi tự dò thủ công hàng loạt trang `contact_sheet*.jpg`, hãy để `shot_indexer.py` (dùng **SigLIP 2 ONNX** đa ngôn ngữ + `PySceneDetect` + OpenCV kiểm tra độ tối, đứng hình, talking-head và chữ cháy đáy) tách toàn bộ video nguồn thành các shot nguyên tử sạch điểm cắt và tìm sẵn **Top 3–5 ứng viên sát nghĩa nhất** cho từng câu thoại:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_indexer.py" `
  index-sources --sources-dir "<episode_root>\sources"

& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\shot_indexer.py" `
  match-plan --plan "<run_dir>\shot_sheet.json" `
  --sources-dir "<episode_root>\sources" `
  --out "<run_dir>\shot_matches.json" `
  --top-k 5 --render-sheets
```
*(Có thể truyền `--plan "<run_dir>\script_draft.json"` hoặc dùng qua `studio_pipeline.py index-shots` / `match-shots`. Nếu vừa tải video mới bằng `media_ingest.py`, thêm `--index-shots` để lập chỉ mục ngay).*

- Đọc các trang ảnh gọn trong `<run_dir>\candidate_sheets\matches_p*.jpg` bằng `read_file` để chốt nhanh ứng viên Top-1/Top-2/Top-3 (lưu ý các cờ cảnh báo `[TH]` talking-head, `[SUB]` chữ ở đáy, `[STATIC]` đứng hình, `[USED]` đã dùng).
- Với các shot chốt cuối cùng còn nghi ngờ điểm cắt hoặc cần soi kỹ mép `[start, end]`, tiếp tục xác nhận theo Bước 3B bên dưới.

### Bước 3B — Soi `contact_sheet` Đa Trang, Chọn Mốc Giây Sạch Điểm Cắt & Chia Cụm Subagent

1. **Đọc TOÀN BỘ các trang `contact_sheet*.jpg`** (`contact_sheet.jpg`, `contact_sheet_p02.jpg`, ...) trong `sources\<slot>\shot_grid\` bằng `read_file`, kết hợp đọc `grid_index.json["detected_scenes"]`.
   - Tuyệt đối không đoán mò timestamp ở khoảng trống chưa xem.
   - Chọn `[start, end]` **nằm trọn bên trong 1 cảnh đơn nhất** (`Cut s-e`), **cấm cắt ngang ranh giới chuyển cảnh** của video gốc (tránh đầu shot là cảnh A, giữa/cuối shot bất ngờ nhảy sang cảnh B).
   - Với mọi đoạn cắt nghi ngờ hoặc cần độ chính xác cao, chạy soi strip 3 frame `START | MID | END` trước khi điền vào `script_plan.json`:
     ```powershell
     & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\visual_matcher.py" inspect-window `
       --video "<episode_root>\sources\source_01\raw_video.mp4" `
       --start 28.0 --end 34.0 `
       --out "<run_dir>\_inspect_tmp\s01_shot07.jpg"
     ```
2. **Chống quá tải context với video dài (`> 25 shots`):**
   - Không để 1 Agent vừa viết văn vừa nhồi tay 120–150 shots trong một lượt. Hãy chia kịch bản thành các cụm **`4–6 scenes`** và giao từng cụm cho Subagent gán nguồn + soi `contact_sheet` + gắn `spoken_anchor` chuẩn xác từng nhịp, sau đó ghép lại thành `script_plan.json`.
3. **Loại bỏ ngay mọi đoạn video/ảnh có:**
   - Watermark / chữ bán stock / số điện thoại / logo kênh góc màn hình không cắt sạch được bằng `crop_expr`.
   - Phụ đề tiếng nước ngoài hoặc tiêu đề cháy sẵn giữa khung hình.
   - Ảnh tĩnh hoặc khung hình video kém chất lượng: mờ out-of-focus, vỡ hạt/pixelated, độ phân giải thấp phóng to (`< 1080px`), nhiễu nén JPEG nặng, hoặc ảnh chụp màn hình/thumbnail bị cắt méo.
   - Shot biểu đồ tách riêng đứng trơ trên nền đặc (`synthetic_card: true` hoặc file `source_gfx_*.mp4` nền kín) trên kênh Video-First — bắt buộc chuyển sang dạng nổi trực tiếp trên video thật (`kinetic_overlay` + `"theme": "transparent_overlay"`, kèm `"bg_blur": true` khi nền rối).
   - Bản đồ khu vực Việt Nam/Biển Đông từ nguồn ngoài trên kênh `vi` thiếu Hoàng Sa, Trường Sa hoặc dính đường lưỡi bò (thay bằng `map_zoom` / `doc_renderer` nội bộ).

---

### Bước 4 — Cổng Chặn Kỹ Thuật Pre-Render (`audit-scenes --strict-cuts` + `audit-plan`)

Chạy bắt buộc trước khi render verify sheet / MP4:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\visual_matcher.py" audit-scenes `
  --plan "<run_dir>\script_plan.json" --strict-cuts --strict-exit

& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\compliance_guard.py" `
  --channel <channel_id> audit-plan --plan "<run_dir>\script_plan.json" --strict-exit
```

Phải xử lý sạch 100% các lỗi chặn:
- `TRÔI MỐC THOẠI CẤP SHOT (SHOT ANCHOR OVERRUN)`: chia thêm shot hoặc chỉnh lại `spoken_anchor` cho vừa cửa sổ hình.
- `CẮT ĐÈ NHIỀU CẢNH TRONG 1 SHOT` / `CẮT QUA ĐIỂM CHUYỂN CẢNH`: co `[start, end]` về gọn 1 cảnh đơn hoặc tách làm 2 shot.
- `KHOẢNG MÙ CHƯA SOI KHUNG HÌNH`: chạy lại `inspect-shots --max-frames 96` hoặc `inspect-window`.

---

### Bước 5 — Cổng Kiểm Toán Mù Độc Lập (`Blind 3-Frame QA`) Trước Khi Xuất MP4

`visual_matcher.py` có thể chặn lỗi kỹ thuật nhưng không tự nhìn được ảnh thật có khớp nghĩa câu nói hay không. Vì vậy **bắt buộc** chạy chế độ kiểm toán mù (ẩn `Source:` và dòng tự khai `visual_verified`, chỉ hiển thị dải 3 khung hình thật `START | MID | END` + trọn câu thoại `Voice:`):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\visual_matcher.py" render-verify-sheet `
  --plan "<run_dir>\script_plan.json" `
  --out-dir "<run_dir>\verify_sheets" `
  --blind
```
*(hoặc chạy gộp toàn bộ 4 cổng qua `& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" gate-plan --channel <channel_id> --plan "<run_dir>\script_plan.json"`).*

- **Bắt buộc gọi một Subagent `research` độc lập** (chưa từng tham gia soạn `script_plan.json`) dùng `read_file` duyệt **100% các trang `verify_sheets\blind_verify_sheet_*.jpg`** từ trang đầu đến trang cuối.
- Subagent kiểm toán chỉ đối chiếu **3 ảnh thật (`START | MID | END`)** với **câu thoại (`Voice`)** ngay bên dưới mỗi thẻ và xuất biên bản `verify_sheets\blind_qa_verdict.json` theo đúng schema:
  ```json
  {
    "plan_shots_hash": "<16-char hash lấy từ blind_verify_manifest.json>",
    "reviewer": "research_subagent_blind_qa",
    "shots": [
      {"shot_num": 1, "scene_id": "scene_01", "verdict": "PASS", "reason": "..."}
    ]
  }
  ```
  *(Lưu ý: `video_builder.py` khóa cứng — sẽ tự động chặn dựng MP4 nếu thiếu `blind_qa_verdict.json`, `plan_shots_hash` cũ/lệch so với `script_plan.json` hiện tại, thiếu số lượng shot, hoặc còn bất kỳ shot nào `"verdict": "FAIL"`).*
- Subagent kiểm toán chỉ ra danh sách mọi shot:
  1. Hình ảnh lệch vật thể / sai ngữ cảnh / sai niên đại lịch sử so với câu thoại.
  2. Cảnh đầu hợp lệ nhưng `MID` hoặc `END` bị nhảy cảnh lạ, tối đen, hoặc hiện chữ cháy giữa màn hình.
  3. Ảnh tĩnh/video mờ vỡ hạt kém chất lượng, lạm dụng ảnh tĩnh ở chỗ có thể dùng B-roll quay thật, biểu đồ bị tách riêng thành slide nền đặc thay vì nổi trên video thật (`transparent_overlay`), hoặc số liệu biểu đồ không khớp câu thoại.
  4. **Kiểm tra riêng `0–30s` đầu:** Khung hình mở đầu (`0–5s`) có ăn khớp lời hứa Tiêu đề/Thumbnail và đủ sức hút thị giác không; nhóm Video-First có bị dính ảnh tĩnh sớm trong `0–15s` hoặc shot quá dài gây tụt nhịp không.
- Thay thế toàn bộ các shot bị Subagent kiểm toán đánh rớt trong `script_plan.json`, chạy lại `render-verify-sheet --blind` cho các trang sửa tới khi đạt **100% PASS** mới chạy `video_builder.py`.
- Sau khi `video_builder.py` chạy xong, kiểm tra trường `"overrun_shots"` trong `build_result.json` phải có `"count": 0` (hoặc sửa ngay nếu còn shot nào bị hụt cửa sổ > 1.0s).
