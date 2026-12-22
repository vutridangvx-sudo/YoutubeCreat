# Quy Tắc Bắt Buộc Khi Tạo Video & Viết Code (`D:\social-video-pipeline`)

Áp dụng tự động cho mọi kênh trong `config/channels/*.json` (tra cứu qua `studio_pipeline.py validate-configs` hoặc `describe --channel <id>`).

---

## 1. Kiến Trúc Shared Core vs Riêng Kênh & Luồng 7 Giai Đoạn

- **SSOT:** [`docs/studio_pipeline_blueprint.md`](docs/studio_pipeline_blueprint.md) | **Orchestrator:** [`src/studio_pipeline.py`](src/studio_pipeline.py) (`status` → `discover` → `gate-draft` → `hunt` → `gate-plan` → `build` → `publish-sync`, kèm `validate-configs --strict-exit` và `garden --run-tests`).
- **4 nhóm skill dùng chung:** Săn ngách (`cross-market-niche-arbitrage`, `japan-niche-hunter`, `indonesia-niche-hunter`, `channel-to-skill-extractor`), [`youtube-packaging-director`](.agents/skills/youtube-packaging-director/SKILL.md), [`script-review-director`](.agents/skills/script-review-director/SKILL.md), [`shot-visual-director`](.agents/skills/shot-visual-director/SKILL.md), [`broadcast-motion-director`](.agents/skills/broadcast-motion-director/SKILL.md).
- **Phần riêng từng kênh:** Chỉ nằm tại `config/channels/<channel_id>.json` và `.agents/skills/<channel_skill>/SKILL.md` (chỉ chứa DNA biên tập, ngôi xưng, ranh giới pháp lý thị trường; không lặp luật chung).

---

## 2. Gói Xuất Bản YouTube & Companion Kit

Đặc tả JSON, ngưỡng ký tự và CLI nằm tại [`docs/agent_playbooks/youtube_publish_and_companion_spec.md`](docs/agent_playbooks/youtube_publish_and_companion_spec.md). Mọi video (`16:9` & `9:16`) phải xuất đủ MP4 + metadata sạch:

1. **Tiêu đề (`title_options`):** `≥ 3` phương án A/B; `≤ 100` ký tự (vàng `50–65` Latin, `22–38` `ja`), từ khóa chính trong 40 ký tự đầu, bổ trợ Thumbnail (`overlap < 35%`). Cấm dấu ngoặc nhọn, ALL CAPS, `!!!???`, mạo danh báo chí (NĐ 147/2024) và tên nền tảng đối thủ (*TikTok, CapCut, Douyin...*).
2. **Mô tả (`video_description`, `caption`, `hashtags`, `pinned_comment`):** `600–2.200` ký tự (`≤ 5.000`), 2 dòng đầu `120–160` ký tự chứa từ khóa chính, Chapters từ `00:00` (`≥ 3` mốc, mỗi chương `≥ 10s`), miễn trừ NĐ 147/2024 và `3–5` hashtags cuối bài; dùng `→`, `≥`, `≤` thay dấu ngoặc nhọn, không nhồi danh sách tag phẩy.
3. **Thẻ (`youtube_tags`):** `5–12` thẻ sát chủ đề, tổng `≤ 450` ký tự (`≤ 500` trần YouTube), không `#`, không dấu phẩy trong thẻ, không tên đối thủ (`studio_pipeline.py seo-research`).
4. **Thumbnail (`thumbnail_16x9.jpg` / `thumbnail_9x16.jpg`):** Theo [`youtube-packaging-director`](.agents/skills/youtube-packaging-director/SKILL.md) (`3–6` từ, `2–3` tầng chữ, `subline: ""` trên `16:9`), điểm [`src/packaging_guard.py`](src/packaging_guard.py) `≥ 80/100`. Ảnh AI sinh nền phải 0 chữ rồi ghép qua [`src/thumbnail_builder.py`](src/thumbnail_builder.py); bắt buộc kiểm tra trực quan qua `read_file` (Squint Test `160×90px`).
5. **5 thông số Studio ([`src/youtube_metadata.py`](src/youtube_metadata.py)):** Kinh tế/Bình luận/Bản đồ/Tài chính chọn `Education (27)`, Vũ trụ/Công nghệ/OSINT chọn `Science & Technology (28)` (tập thuần AI/phần cứng của `goc_nhin_vu` dùng `28`). Mặc định `Scheduled` giờ vàng `UTC+7`, `subtitles.srt` sạch, `end_screen` (`5–20s` cuối) hoặc `Related video` cho Short, `info_cards` sau giây 45 (`≤ 30` ký tự), `1–2` `video_quizzes` cho tập dài (đáp án `≤ 80`, giải thích `≤ 500`; tắt ở kênh nghe ngủ).
6. **Companion Kit ([`src/companion_kit.py`](src/companion_kit.py)):** Tập dài xuất `social_posts.md` (Community + Poll `≤ 65` ký tự/mục + bài MXH). Kênh `companion_short_policy: "required"` dựng thêm Teaser Short `9:16` (`35–65s`) gắn `Related video`; kênh `optional_sleep_safe` không tự dựng Short cắt nhanh.

---

## 3. Cách Ly Tuyệt Đối Nguồn Tư Liệu Giữa Các Tập

- Mọi tập mới phải tự săn, kiểm duyệt và tải B-roll/ảnh vào `runs/<channel_id>/<episode_slug>/sources/` của **chính tập đó** (`long/` và `short/` cùng `<episode_slug>/` dùng chung kho `sources/`).
- Cấm trỏ `source_video_path`, `field_sfx_override`, `thumbnail.bg_video_path` hoặc chép `raw_video.mp4` từ tập/dự án khác; [`src/project_isolation.py`](src/project_isolation.py) chặn cứng kể cả khi có `--skip-compliance`.

---

## 4. Đồng Bộ Hình–Thoại, Archetype & Phụ Đề Phát Sóng

1. **Đạo diễn shot & Kiểm toán mù ([`shot-visual-director`](.agents/skills/shot-visual-director/SKILL.md)):** Tuân thủ tỷ lệ `production_archetype` trong `config/channels/<id>.json` (`editorial_commentary` `≥ 65–75%` B-roll thật / `≤ 9–15%` ảnh tĩnh; `documentary_broll` `≥ 50%`; `map_motion_doc` `≥ 25%`; `explainer_motion_2d`; `illustrated_storytelling`; `audio_first_ambient`). Khi `require_verify_sheet_before_render: true`, bắt buộc chạy `visual_matcher.py audit-scenes --strict-cuts --strict-exit`, `render-verify-sheet --blind` và giao Subagent `research` độc lập chấm `100% PASS` trên `START | MID | END`.
2. **Số liệu phụ đề ([`src/video_builder.py`](src/video_builder.py)):** Viết `narration` bằng ký tự chuẩn (`70%`, `0,03%`, `$300 tỷ`, `€139,6 tỷ`, `37°C`, `60 m²`); hệ thống tự đọc chữ cho TTS và khôi phục ký tự trên `subtitles.srt` (`verify_clean_subtitles()`).
3. **Khóa `spoken_anchor` & `kinetic_overlay`:** Cảnh `≥ 4` shot và mọi shot có `kinetic_overlay` (từ shot #2) bắt buộc gắn `spoken_anchor` (4–8 từ đầu câu/vế); dùng đúng schema `spec_counter`, `versus_split`, `reticle_stat` và lọc sạch chữ cháy đáy B-roll gốc.

---

## 5. Hook 30 Giây Đầu, Kết Bài 2 Nhịp & Review Kịch Bản Độc Lập

1. **First-30s Retention Hook (`0–10s` với Short):** `0–5s` khớp ngay Tiêu đề + Thumbnail bằng con số/nghịch lý (bỏ lời chào kênh); `5–15s` đẩy quy mô/tương phản; `15–30s` mở câu hỏi bỏ ngỏ (`Open Loop`). Nhóm Video-First giữ nhịp `2.0–3.5s/shot`, `0` ảnh tĩnh trong `0–15s`, `≥ 1` điểm nhấn thị giác trong `0–20s`; nhóm Đồ họa/Trầm lắng mở bằng chuyển động mượt ấn tượng.
2. **Kết bài `16:9` (`10–15s` cuối) & Nút Đăng Ký Nổi:** Nhịp 1 nêu câu hỏi chốt/chi tiết thực địa; Nhịp 2 (`5–8s` cuối) cảm ơn + mời bình luận + kêu gọi đăng ký tự nhiên (miễn voiceover CTA cho Short `9:16` và kênh nghe ngủ `kosmos_nauka_pl`, `kosmos_wissen_de`). Tập dài `16:9` (trừ kênh nghe ngủ) mặc định bật `subscribe_corner_badge` ([`src/subscribe_badge.py`](src/subscribe_badge.py)); mẫu câu theo thị trường xem tại [`docs/agent_playbooks/youtube_publish_and_companion_spec.md`](docs/agent_playbooks/youtube_publish_and_companion_spec.md).
3. **Review kịch bản độc lập ([`script-review-director`](.agents/skills/script-review-director/SKILL.md)):** Trước khi săn B-roll, giao Subagent `research` độc lập chấm 5 trục ra `script_review_report.md` đạt `Status: PASSED` (`≥ 80/100`, `0` lỗi `Critical`/`High`). Giữ nguyên tắc **Content-First Duration** (không cắt dữ kiện hay bôi chữ để ép khung phút).

---

## 6. Chủ Quyền Bản Đồ Việt Nam (NĐ 14/2022/NĐ-CP)

- **Kênh thị trường Việt Nam (`target_market: "vi"`):**
  1. Mọi bản đồ có Việt Nam, Biển Đông, Đông Nam Á, Châu Á hoặc Thế giới bắt buộc hiển thị đầy đủ **Quần đảo Hoàng Sa & Quần đảo Trường Sa** (`show_vn_islands: true`) qua [`src/map_animator.py`](src/map_animator.py) hoặc [`src/doc_renderer.py`](src/doc_renderer.py) (cấm dùng AI sinh ảnh vẽ bản đồ khu vực này).
  2. Cấm tuyệt đối đường chín đoạn / chữ U (*đường lưỡi bò, nine-dash, Tam Sa, Tây Sa, Nam Sa, Xisha, Nansha*).
  3. Mọi B-roll bản đồ ngoài hoặc thumbnail liên quan phải kiểm tra qua `read_file` và khai báo `"map_sovereignty_verified": true` kèm frame bằng chứng ([`src/compliance_guard.py`](src/compliance_guard.py) chặn cứng nếu thiếu).
- **Kênh thị trường nước ngoài (`target_market != "vi"`):** Dùng chuẩn quốc tế (`map_standard: "international"`, cho phép `show_vn_islands: false`).

---

## 7. Đồ Họa Phát Sóng, Tiết Chế Đỏ `75/20/5` & Khóa Cứng YPP

1. **Đồ họa & Motion ([`broadcast-motion-director`](.agents/skills/broadcast-motion-director/SKILL.md)):** Áp dụng cho `remotion/`, [`src/editorial_graphics.py`](src/editorial_graphics.py), [`src/doc_templates/renderer.html`](src/doc_templates/renderer.html), [`src/web_graphics.py`](src/web_graphics.py), [`src/tactical_graphics.py`](src/tactical_graphics.py): tuân thủ **AI-Slop Ban List**, **Strict Chart Grammar** (4 dạng chuẩn, biểu đồ nổi `transparent_overlay` trên video thật cho kênh Video-First), **Clean Frame** (`burn_subtitles_long: false` cho `vi`/`pl`/`de`, telop `true` cho `ja`), và tỷ lệ **`75 / 20 / 5`** (tối đa `≤ 5%` diện tích & `≤ 25%` shot đồ họa dùng Đỏ Đất `#C84B31`/`#B83B2A`, cấm `#FF0000`).
2. **Cổng Guard & Hậu kiểm ([`src/compliance_guard.py`](src/compliance_guard.py), [`src/graphics_guard.py`](src/graphics_guard.py), [`src/post_render_qa.py`](src/post_render_qa.py)):** Cấm `script_plan.json` ghi đè `target_market` kênh `vi`; chặn `--skip-compliance` / `--skip-post-qa` nếu thiếu `--emergency-override-reason ≥ 15` ký tự; hậu kiểm MP4 chạy `blackdetect` + `freezedetect` (`max_freeze_sec ≤ 6.0s` Video-First; `explainer_motion_2d` biến đổi mỗi `3–5s`) xuất `qa_report.json` + `qa_preview_sheet.jpg`.
3. **An toàn YPP:** Tổng hợp `≥ 2–3` nguồn độc lập và bản địa hóa (`research_sources` / `source_credits`, cấm dịch 1:1); chỉ bật `ai_disclosure.has_realistic_synthetic_media` khi có media AI giả lập giống thật dễ gây nhầm lẫn.

---

## 8. Phân Luồng Chủ Đề (`Topic-First Gate`), Notion Sync & Autopilot

1. **Topic-First & Chống trùng ([`src/channel_manager.py`](src/channel_manager.py)):** Mọi ứng viên (kể cả `VI → JA/PL/DE` kiểm chứng lại từ nguồn sơ cấp quốc tế) phải gắn 3 nhãn `(channel_id + pillar, lý do khớp kênh, ranh giới loại trừ kênh khác)` hoặc `NEW_CHANNEL_OR_SKIP`. Trước khi viết chạy `studio_pipeline.py`: `inventory` → `check-topic --strict-exit` → `topic-audit` (chặn trùng chủ đề `≥ 45%`, slug `≥ 60%`, cùng chủ thể + góc gần `≥ 30%`, kênh anh em `≥ 55%`; góc mới cần `distinct_angle_justification ≥ 30` ký tự). Khi đã đăng, chạy `mark-published` + đồng bộ Notion.
2. **Notion Sync, `_cache/` & Zero-Touch Autopilot:** Quy trình đồng bộ Notion, vá nóng `incremental_cache.py`, `compact_transcript.py`, `plan_delta.py`, `visual_style_router.py`, `.otio` và `studio_pipeline.py autopilot` + [`src/studio_cdp_uploader.py`](src/studio_cdp_uploader.py) nằm tại [`docs/agent_playbooks/notion_and_zero_command_ops.md`](docs/agent_playbooks/notion_and_zero_command_ops.md).
3. **Điều phối `agy` CLI:** Cho phép dùng `agy -p ...` cho tác vụ song song theo [`docs/agent_playbooks/agy_cli_orchestration.md`](docs/agent_playbooks/agy_cli_orchestration.md).

---

## 9. Kỷ Luật Chống AI Slop & Rule Bloat (`pstack` + `Samwise Gardener`)

1. **Code thắng Văn bản:** Ưu tiên chặn lỗi bằng **(1) Python Guard / AST Check / Unit Test** (`src/*_guard.py`, `tests/`) → **(2) Skill / Playbook** (`docs/agent_playbooks/`, `.agents/skills/`) → **(3) Tối đa 1 dòng con trỏ ở `AGENTS.md`** (ngân sách **`≤ 18,500` bytes**).
2. **Luật 3 Lần (`3-Strike Rule`):** Lỗi lặp `1–2` lần chỉ sửa cục bộ và ghi `WATCHING` tại `data/gardener_ledger.json`; chỉ thăng hạng lên Guard/Skill khi lặp `≥ 3` lần hoặc mức `bug`.
3. **Kiểm chứng & Dọn rác ([`src/codebase_gardener.py`](src/codebase_gardener.py) / [`tools/run_gardener.cmd`](tools/run_gardener.cmd)):** Mọi chỉnh sửa phải kèm kết quả chạy test/guard thực tế; định kỳ chạy `studio_pipeline.py garden --run-tests` để kiểm toán AST, con trỏ tài liệu, bằng chứng `runs/`, và tách `_cache` tập đã đăng khỏi tập chưa đăng.
