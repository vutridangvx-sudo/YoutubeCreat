# Quy Tắc Bắt Buộc Khi Tạo Video & Viết Code (`D:\social-video-pipeline`)

Áp dụng tự động cho toàn bộ kênh khai báo trong `config/channels/*.json` (tra cứu danh sách & thông số thực tế qua `studio_pipeline.py validate-configs` hoặc `describe --channel <id>`).

---

## 1. Kiến Trúc Shared Core vs Riêng Kênh & Luồng 7 Giai Đoạn

- **Tài liệu SSOT:** [`docs/studio_pipeline_blueprint.md`](docs/studio_pipeline_blueprint.md) | **Orchestrator:** [`src/studio_pipeline.py`](src/studio_pipeline.py) (`status` → `discover` → `gate-draft` → `hunt` → `gate-plan` → `build` → `publish-sync`, kèm `validate-configs --strict-exit` và `garden --run-tests`).
- **4 nhóm skill dùng chung:** Nhóm săn ngách (`cross-market-niche-arbitrage`, `japan-niche-hunter`, `indonesia-niche-hunter`, `channel-to-skill-extractor`), [`youtube-packaging-director`](.agents/skills/youtube-packaging-director/SKILL.md), [`script-review-director`](.agents/skills/script-review-director/SKILL.md), [`shot-visual-director`](.agents/skills/shot-visual-director/SKILL.md), và [`broadcast-motion-director`](.agents/skills/broadcast-motion-director/SKILL.md).
- **Phần riêng từng kênh:** Chỉ nằm tại đúng 2 nơi — `config/channels/<channel_id>.json` và 1 skill kênh mỏng `.agents/skills/<channel_skill>/SKILL.md` (chỉ chứa DNA biên tập, ngôi xưng, ranh giới pháp lý riêng thị trường; không lặp lại luật dùng chung).

---

## 2. Gói Xuất Bản YouTube Trọn Bộ & Companion Kit

Chi tiết mẫu JSON, ngưỡng ký tự và lệnh CLI nằm tại [`docs/agent_playbooks/youtube_publish_and_companion_spec.md`](docs/agent_playbooks/youtube_publish_and_companion_spec.md). Mọi video (`16:9` lẫn `9:16`) bắt buộc xuất đủ bộ metadata sạch kèm file MP4:

1. **Tiêu đề (`title_options`):** Tối thiểu 3 phương án A/B; trần cứng `≤ 100` ký tự, độ dài vàng `50–65` ký tự Latin (`22–38` ký tự `ja`), đặt từ khóa chính trong 40 ký tự đầu, bổ trợ Thumbnail (`overlap < 35%`). Cấm dấu ngoặc nhọn `<` `>`, ALL CAPS, spam `!!!???`, mạo danh báo chí (NĐ 147/2024), và tên nền tảng đối thủ (*TikTok, CapCut, Douyin...*).
2. **Mô tả (`video_description`, `caption`, `hashtags`, `pinned_comment`):** `video_description` 600–2.200 ký tự (`≤ 5.000`), 2 dòng đầu 120–160 ký tự chứa từ khóa chính, Chapters bắt đầu `00:00` (`≥ 3` mốc, mỗi chương `≥ 10s`), miễn trừ NĐ 147/2024 và `3–5` hashtags ở cuối. Dùng `→`, `≥`, `≤` thay cho `<` `>`; không nhồi tag ngăn dấu phẩy vào Mô tả.
3. **Thẻ (`youtube_tags`):** `5–12` thẻ sát chủ đề, tổng ngân sách `≤ 450` ký tự (tối đa YouTube `500`), không `#`, không dấu phẩy trong 1 thẻ, không tên kênh đối thủ (trích lọc qua `studio_pipeline.py seo-research`).
4. **Thumbnail (`thumbnail_16x9.jpg` / `thumbnail_9x16.jpg`):** Kích hoạt [`youtube-packaging-director`](.agents/skills/youtube-packaging-director/SKILL.md). Nguyên tắc 0,5 giây (3–6 từ, 2–3 tầng chữ), bỏ `subline` trên `16:9` (`""`), điểm [`src/packaging_guard.py`](src/packaging_guard.py) `≥ 80/100`. Nếu sinh ảnh nền bằng `image-generator`, chỉ tạo ảnh không chữ rồi ghép chữ qua [`src/thumbnail_builder.py`](src/thumbnail_builder.py). **Bắt buộc dùng `read_file` kiểm tra trực quan thumbnail** (kèm Squint Test `160×90px`) trước khi bàn giao.
5. **Danh mục & 5 thông số YouTube Studio (`src/youtube_metadata.py`):** Nhóm Kinh tế/Bình luận/Bản đồ/Tài chính chọn `Education (ID 27)`; nhóm Vũ trụ/Công nghệ/OSINT chọn `Science & Technology (ID 28)` (tập thuần AI/phần cứng của `goc_nhin_vu` chuyển sang ID 28). Mặc định `Đã lên lịch (Scheduled)` quy đổi giờ vàng sang `UTC+7`; xuất `subtitles.srt` sạch; tính khung `end_screen` (`5–20s` cuối) hoặc `Related video` cho Short; `info_cards` đặt sau giây 45 (`teaser_text`/`custom_message ≤ 30` ký tự); soạn `1–2` `video_quizzes` cho tập dài (đáp án `≤ 80` ký tự, giải thích `≤ 500` ký tự; tắt ở kênh nghe ngủ).
6. **Companion Kit (`src/companion_kit.py`):** Mọi tập dài xuất `social_posts.md` (Community Text + Poll `≤ 65` ký tự/lựa chọn + bài mạng xã hội theo thị trường). Kênh `companion_short_policy: "required"` dựng thêm Teaser Short `9:16` (`35–65s`) bóc 1 chi tiết đắt giá kèm hướng dẫn gắn `Related video`; kênh `optional_sleep_safe` không tự dựng Short cắt nhanh.

---

## 3. Cách Ly Tuyệt Đối Nguồn Video Giữa Các Dự Án

- Mọi tập mới bắt buộc tự săn, kiểm duyệt và tải B-roll vào `runs/<channel_id>/<episode_slug>/sources/` của **chính tập đó** (luồng `long/` và `short/` trong cùng `<episode_slug>/` được dùng chung kho `sources/`).
- Tuyệt đối không trỏ `source_video_path`, `field_sfx_override`, `thumbnail.bg_video_path` hay copy `raw_video.mp4` từ tập/dự án khác; [`src/project_isolation.py`](src/project_isolation.py) chặn cứng mọi vi phạm kể cả khi truyền `--skip-compliance`.

---

## 4. Đồng Bộ Hình–Thoại, Archetype & Phụ Đề Phát Sóng

1. **Kích hoạt [`shot-visual-director`](.agents/skills/shot-visual-director/SKILL.md) & tuân thủ `production_archetype` trong `config/channels/<id>.json`:**
   - `editorial_commentary` (Video-First `≥ 65–70%` B-roll quay thật, ảnh tĩnh `≤ 12–15%`, tối đa 2 shot ảnh liên tiếp), `documentary_broll` (`≥ 50%` B-roll), `map_motion_doc` (`≥ 25%` B-roll, tối đa 6 shot bản đồ/đồ họa liên tiếp), `explainer_motion_2d` (đồ họa 2D/Remotion/chart `60–100%`), `illustrated_storytelling` (chuỗi ảnh minh họa có Ken Burns/parallax), `audio_first_ambient` (nền dịu mắt cho sleep/podcast).
   - Trước khi dựng MP4 mọi video có `scenes[]` bật `require_verify_sheet_before_render: true`, bắt buộc chạy `visual_matcher.py audit-scenes --strict-cuts --strict-exit` và `render-verify-sheet --blind`, giao Subagent `research` độc lập soi 100% dải 3 khung hình `START | MID | END`.
2. **Số liệu & ký tự trên phụ đề:** Viết `narration` bằng ký tự chuẩn (`70%`, `0,03%`, `$300 tỷ`, `€139,6 tỷ`, `37°C`, `60 m²`); [`src/video_builder.py`](src/video_builder.py) tự chuyển chữ cho TTS và khôi phục ký tự chuẩn trên `subtitles.srt` (`verify_clean_subtitles()` chặn nếu lọt chữ *"phần trăm"* / *"đô la"* sau số).
3. **Khóa `spoken_anchor` & `kinetic_overlay`:** Phân cảnh `≥ 4` shot và shot có `kinetic_overlay` (từ shot #2) bắt buộc có `spoken_anchor` (4–8 từ đầu câu nhắc đúng chi tiết đó). Dùng đúng schema `spec_counter`, `versus_split`, `reticle_stat`; loại bỏ hoặc crop sạch phụ đề cháy sẵn ở đáy B-roll gốc.

---

## 5. Hook 30 Giây Đầu, Kết Bài 2 Nhịp & Review Kịch Bản Độc Lập

1. **First-30s Retention Hook (`0–10s` cho Short):**
   - `0–5s` (Click Confirmation): Khớp ngay Tiêu đề + Thumbnail bằng con số/nghịch lý cụ thể; bỏ hoàn toàn lời chào kênh và câu dẫn trừu tượng.
   - `5–15s` (Stakes / Contrast): Đẩy mức độ ảnh hưởng hoặc tương phản đếm được.
   - `15–30s` (Open Loop): Mở câu hỏi bỏ ngỏ hoặc hứa hẹn cơ chế giải mã ở phần sau.
   - Nhịp dựng `0–30s`: nhóm Video-First siết `2.0–3.5s/shot`, `0` ảnh tĩnh trong `0–15s`, tối thiểu 1 điểm nhấn thị giác trong `0–20s`; nhóm Đồ họa/Trầm lắng mở bằng khung hình chuyển động mượt rõ rệt.
2. **Kết bài Video Dài `16:9` (10–15s cuối, End-Screen Safe):** Đặt **Câu hỏi chốt / chi tiết thực địa** trước, rồi mới tới **Mời bình luận / yêu cầu chủ đề + Lời cảm ơn ngắn** (4–5s cuối; bỏ văn mẫu xin Like/Subscribe). Miễn chèn lời cảm ơn vào voiceover đối với Short `9:16` và kênh nghe ngủ (`kosmos_nauka_pl`, `kosmos_wissen_de`). Mẫu câu chuẩn theo thị trường nằm trong [`docs/agent_playbooks/youtube_publish_and_companion_spec.md`](docs/agent_playbooks/youtube_publish_and_companion_spec.md).
3. **Cổng Review Kịch Bản Độc Lập ([`script-review-director`](.agents/skills/script-review-director/SKILL.md)):** Sau khi viết xong `script_draft.json` / `script_plan.json` / `bilingual_review.md` và trước khi trình duyệt hoặc săn B-roll, giao Subagent `research` độc lập phản biện 5 trục và xuất `script_review_report.md` đạt `Status: PASSED` (`≥ 80/100`, 0 lỗi `Critical`/`High`).
4. **Content-First Duration:** Các thông số độ dài chỉ là mốc tham khảo nhịp kênh; không cắt bớt dữ kiện hay bôi chữ vô nghĩa chỉ để ép vừa khung phút.

---

## 6. Chủ Quyền Bản Đồ Việt Nam (NĐ 14/2022/NĐ-CP)

- **Áp dụng bắt buộc cho mọi kênh thị trường Việt Nam (`target_market: "vi"`):**
  1. Mọi bản đồ có lãnh thổ Việt Nam, Biển Đông, Đông Nam Á, Châu Á hoặc Thế giới bắt buộc hiển thị đầy đủ **Quần đảo Hoàng Sa & Quần đảo Trường Sa** (`show_vn_islands: true`).
  2. Ưu tiên dùng engine vector nội bộ ([`src/map_animator.py`](src/map_animator.py) `map_zoom` hoặc [`src/doc_renderer.py`](src/doc_renderer.py)); không dùng AI sinh ảnh tự vẽ bản đồ khu vực này.
  3. Cấm tuyệt đối đường chín đoạn / đường chữ U (*đường lưỡi bò, nine-dash, Tam Sa, Tây Sa, Nam Sa, Xisha, Nansha*).
  4. Mọi B-roll bản đồ ngoài hoặc thumbnail khu vực này phải kiểm tra trực quan qua `read_file` và khai báo `"map_sovereignty_verified": true` kèm bằng chứng khung hình trên đĩa ([`src/compliance_guard.py`](src/compliance_guard.py) chặn cứng nếu thiếu).
- **Ngoại lệ thị trường nước ngoài (`target_market != "vi"`):** Dùng chuẩn bản đồ quốc tế (`map_standard: "international"`, cho phép `show_vn_islands: false`).

---

## 7. Đồ Họa Phát Sóng, Tiết Chế Đỏ `75/20/5` & Khóa Cứng YPP

1. **Đồ họa & Motion:** Tự động tuân thủ [`broadcast-motion-director`](.agents/skills/broadcast-motion-director/SKILL.md) khi chạm tới `remotion/`, `src/editorial_graphics.py`, `src/doc_templates/renderer.html`, `src/web_graphics.py`, `src/tactical_graphics.py`:
   - Áp dụng **AI-Slop Ban List** (không nền cyber xanh-đen, lưới `64px`, glow pill, bo góc `≥ 20px`, emoji icon, `linear` fade, `idle wobble`) và **Strict Chart Grammar** (chỉ Bar gốc 0, Donut/100% Stacked Bar, Line, Simple 2-Step Flow; cấm `unit_grid`).
   - **Phụ đề theo JSON kênh:** Mặc định Clean Frame (`burn_subtitles_long: false` + `subtitles.srt` rời) cho kênh `vi` / `pl` / `de`; kênh `ja` giữ telop (`true/true`).
   - **Tiết chế màu đỏ `75 / 20 / 5`:** 75% nền/chữ trung tính (`#0D1117`, `#141413`, `#F7F5F0`), 20% màu nhấn điềm tĩnh (`#D8A23A`, `#1D4E89`, `#1F6F64`), tối đa `≤ 5%` diện tích khung hình (`≤ 25%` số shot đồ họa, tối đa 2 shot liên tiếp) dùng Đỏ Đất (`#C84B31` / `#B83B2A`) cho điểm sụt giảm thật; cấm đỏ chói `#FF0000` và hộp đỏ lớn.
2. **Khóa cứng đa kênh ([`src/compliance_guard.py`](src/compliance_guard.py), [`src/graphics_guard.py`](src/graphics_guard.py), [`src/post_render_qa.py`](src/post_render_qa.py)):**
   - Cấm `script_plan.json` ghi đè `target_market` trên kênh `vi`; chặn `--skip-compliance` / `--skip-post-qa` nếu thiếu `--emergency-override-reason` `≥ 15` ký tự.
   - Hậu kiểm MP4 bắt buộc chạy `blackdetect`, `freezedetect` (`max_freeze_sec ≤ 6.0s` với Video-First; phân đoạn `explainer_motion_2d` phải có chuyển động biến đổi mỗi `3–5s`) và xuất `qa_report.json` + `qa_preview_sheet.jpg`.
3. **An toàn YPP cho kênh TTS/2D:** Tổng hợp `≥ 2–3` nguồn độc lập và bản địa hóa dữ kiện (`research_sources` / `source_credits`, cấm dịch 1:1); chỉ tích nhãn `Altered or synthetic content` (`ai_disclosure.has_realistic_synthetic_media`) khi có cảnh/giọng AI giả lập giống thật có nguy cơ gây hiểu nhầm.

---

## 8. Phân Luồng Chủ Đề (`Topic-First Gate`), Notion Sync & Vận Hành Ngầm

1. **Phân luồng kênh & 3 bước trước khi viết (`Topic-First`):**
   - Mọi ứng viên quét (kể cả `VI → JA/PL/DE` — chỉ mượn ý tưởng/hook, 100% số liệu kiểm chứng lại từ nguồn sơ cấp quốc tế) phải gắn 3 nhãn: `(1) channel_id + pillar`, `(2) lý do khớp kênh`, `(3) ranh giới loại trừ kênh khác` (hoặc đánh dấu `NEW_CHANNEL_OR_SKIP`, không ép nhầm kênh).
   - Trước khi viết tập mới chạy đủ 3 lệnh trên `studio_pipeline.py`: `inventory` → `check-topic --strict-exit` → `topic-audit`. Ngay khi người dùng báo đã đăng, chạy `mark-published` + đồng bộ Notion.
2. **Notion Sync, Patch Cache `_cache/`, Zero-Touch Autopilot & Zero-Command UX:**
   - Toàn bộ ID database Notion, 4 điểm kích hoạt đồng bộ, cơ chế vá cục bộ `incremental_cache.py`, `compact_transcript.py`, `plan_delta.py`, `visual_style_router.py`, auto-export `.otio`, và vận hành tự động 2 tầng (`studio_pipeline.py autopilot` + [`src/studio_cdp_uploader.py`](src/studio_cdp_uploader.py)) được quy định tại [`docs/agent_playbooks/notion_and_zero_command_ops.md`](docs/agent_playbooks/notion_and_zero_command_ops.md).
3. **Antigravity CLI (`agy`) — dùng khi cần:** Claude được phép điều phối `agy -p ...` cho việc độc lập/song song; luật cách ly, guard và cổng review vẫn giữ nguyên. Chi tiết tại [`docs/agent_playbooks/agy_cli_orchestration.md`](docs/agent_playbooks/agy_cli_orchestration.md).

---

## 9. Kỷ Luật Chống AI Slop & Rule Bloat (`pstack` + `Samwise Gardener`)

Áp dụng cho cả **lập trình codebase Python** lẫn **pipeline sản xuất video**:

1. **Thang kiểm soát 3 tầng (Code thắng Văn bản):**
   - Khi phát hiện lỗi hệ thống, ưu tiên chặn bằng **(1) Guard Python / AST Check / Unit Test** (`src/*_guard.py`, `tests/`) → **(2) Skill hoặc Disclosed Playbook** (`docs/agent_playbooks/`, `.agents/skills/`) → **(3) Tối đa 1 dòng con trỏ trong `AGENTS.md`** (trần cứng **`≤ 18,500` bytes** để 0% nội dung bị cắt cụt).
2. **Luật 3 Lần (`3-Strike Rule`) chống phình quy tắc:**
   - Lỗi xuất hiện 1–2 lần chỉ sửa cục bộ và ghi nhận trạng thái `WATCHING` trong `data/gardener_ledger.json` — không thêm luật mới vào `AGENTS.md`. Chỉ nâng cấp lên Python Guard / Skill khi mẫu lỗi lặp `≥ 3` lần hoặc thuộc mức `bug` nghiêm trọng.
3. **Chứng minh thực nghiệm & Dọn rác tự động (`studio_pipeline.py garden`):**
   - Mọi chỉnh sửa code/config phải kèm kết quả chạy test/guard thực tế sau lần sửa cuối.
   - Chạy kiểm toán định kỳ bằng [`src/codebase_gardener.py`](src/codebase_gardener.py) (hoặc `tools/run_gardener.cmd`) để quét anti-pattern AST, file mồ côi, link tài liệu gãy, độ đầy đủ bằng chứng kiểm định trong `runs/`, và phân tách `_cache` tập **đã đăng** (dọn an toàn) khỏi `_cache` tập **chưa đăng** (giữ nguyên để vá nóng).
