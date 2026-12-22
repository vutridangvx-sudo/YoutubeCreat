# Playbook Đồng Bộ Notion, Patch Cache & Vận Hành Zero-Command (`D:\social-video-pipeline`)

> Tài liệu tham chiếu vận hành được tách từ [`AGENTS.md`](../../AGENTS.md) theo nguyên tắc **Progressive Disclosure** (`writing-for-agents`). Agent tự động thực thi ngầm toàn bộ chuỗi bên dưới để người dùng chỉ cần nghiệm thu đầu ra cuối cùng.

---

## 1. Quy Tắc Tự Động Đồng Bộ Trạng Thái & Thông Báo Lên Notion

Mọi phiên agent làm việc trong `D:\social-video-pipeline` tự động đồng bộ trạng thái lên Notion theo đúng 4 ID tài nguyên sau:

- **Trang điều phối:** `42bd2da3-5a7a-81da-b9a9-f28c8ae719ac` (`Video Studio Control Center`)
- **DB Kênh Video:** `collection://42bd2da3-5a7a-816c-8ef1-000b1e6359e2`
- **DB Video Queue:** `collection://42bd2da3-5a7a-817a-82eb-000bb79317d6`
- **DB Phễu Ngách AI:** `collection://42bd2da3-5a7a-81c1-ab95-000bb691ecfd`
- **User mention thông báo:** `<mention url="user://17fc76a7-1882-4580-a99b-7a7492a3eba8" />`

### 4 Điểm Kích Hoạt Bắt Buộc
1. **Ngay sau khi soạn xong bản thảo (`script_draft.json` / `bilingual_review.md`):**
   - Tạo hoặc cập nhật dòng tương ứng trên DB `Video Queue` với `Trạng thái = "Đang làm"`, `MP4 sẵn sàng = "__NO__"`.
2. **Ngay sau khi render xong MP4 & chạy `channel_manager.py register-run`:**
   - Chạy script đồng bộ thống kê cục bộ:
     ```powershell
     & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\IAgent\ai-brain\scripts\sync_studio_status.py"
     ```
   - Cập nhật dòng trên DB `Video Queue` sang `Trạng thái = "Đã render - Chờ đăng"`, `MP4 sẵn sàng = "__YES__"`, điền đúng `Thời lượng (s)` và `Run Slug / File`.
   - Cập nhật lại số liệu (`Tổng Prod`, `Chờ đăng`, `Ý tưởng`, `Cập nhật`, `Cảnh báo / Hành động`) trên DB `Kênh Video`.
   - Cập nhật callout `Thông báo tự động` trên `Video Studio Control Center` (giữ nguyên 3 thẻ `<database>`) và gửi 1 `notion-create-comment` ngắn gắn thẻ `<mention url="user://17fc76a7-1882-4580-a99b-7a7492a3eba8" />` báo video đã sẵn sàng đăng.
3. **Ngay sau khi quét ngách (`niche_arbitrage_scanner.py`):**
   - Lọc các ngách/hành lang đạt chuẩn và không bị trùng, tự thêm vào DB `Phễu Ngách AI` với `Trạng thái phễu = "Inbox - Mới quét"`.
4. **Ngay khi người dùng báo đã đăng video kèm link YouTube:**
   - Cập nhật dòng trên DB `Video Queue` sang `Trạng thái = "Đã đăng"`, điền `Link đã đăng`, đồng bộ lại số `Chờ đăng` / `Đã đăng` trên DB `Kênh Video`.

> **Lưu ý kỹ thuật MCP Notion:** Khi gọi `call_mcp_tool` cho `notion_notion`, truyền `properties`, `pages`, `parent`, `data`, `position`, `content_updates` dưới dạng JSON string hợp lệ để tránh lỗi serialization.

---

## 2. Chỉnh Sửa Cục Bộ Không Dựng Lại Toàn Bộ (Universal Incremental Patch Build)

[`src/video_builder.py`](../../src/video_builder.py) kết hợp [`src/incremental_cache.py`](../../src/incremental_cache.py) bật mặc định cho mọi kênh và lưu cache cô lập trong `<run_dir>\_cache\` (không chia sẻ giữa các dự án, giữ nguyên tường lửa [`src/project_isolation.py`](../../src/project_isolation.py)):

1. **Sửa 1 shot B-roll / `crop_expr` / `kinetic_overlay` / `loc_tag`:**
   - Sửa đúng shot đó trong `script_plan.json` rồi chạy lại `video_builder.py --plan <path>\script_plan.json`.
   - Hệ thống giữ nguyên 100% giọng đọc, các shot không đổi (`_cache\segments\`), nhạc nền (`bgm_tactical.mp3` + `mastered_audio.mp3`) và các đoạn hardsub không đổi (`_cache\final_segments\`) — chỉ render lại đúng 1 shot vừa sửa rồi ghép stream-copy (`-c:v copy`).
2. **Sửa 1 câu thoại / sửa phát âm ở 1 phân cảnh (`scenes[i].narration`):**
   - Với VieNeu TTS theo `scenes`, hệ thống hash & cache WAV 48kHz + SRT **theo từng `scene`** (`_cache\voice\`). Chỉ gọi `vndub speak` đọc lại đúng phân cảnh bị sửa rồi nối WAV không mất chất lượng.
3. **Các cờ tăng tốc bổ sung trong `src/video_builder.py`:**
   - `--only-metadata`: Chỉ cập nhật lại **Thumbnail + `post_package.md` + `build_result.json`** (0 giây render video/audio).
   - `--reuse-voiceover`: Ép dùng lại `voiceover.mp3` + `voiceover.srt` cũ.
   - `--reuse-visual`: Dùng lại `clean_visual_*.mp4` hiện có (chỉ chạy lại audio/phụ đề/thumbnail).
   - `--no-cache`: Bỏ qua `_cache\` để dựng sạch hoàn toàn từ đầu khi cần.
   - `--prune-cache`: Dọn các file cache cũ không còn dùng trong `_cache\` sau khi build thành công.
   - **Bảo vệ Hot-Patch:** Giữ nguyên `<run_dir>\_cache\` của các tập **chưa xuất bản** trong lúc chỉnh sửa nhiều vòng để giữ tốc độ vá nóng chỉ vài giây; chỉ dọn `_cache` ở các tập **đã đăng** (hoặc khi người dùng chủ động yêu cầu dọn).

---

## 3. Tự Động Hóa Ngầm: Tiết Kiệm Token Sạch, Đồ Họa Web & Xuất OTIO

**Nguyên tắc tối thượng (`Quality-First Override`):** Tiết kiệm token chỉ thực hiện bằng cách cắt nhiễu kỹ thuật (bỏ trường rác Whisper JSON, tái sử dụng template đã đánh bóng, bỏ soi lại shot cũ không thay đổi). Khi vá 1 cảnh, luôn đọc kèm cảnh liền trước và liền sau (`plan_delta.get_scene_with_context`), và luôn soi mắt trực tiếp 100% shot mới/vừa sửa + Thumbnail + khung hình đồ họa mới.

1. **Nén transcript, vá JSON cục bộ & kiểm dịch payload:**
   - [`src/compact_transcript.py`](../../src/compact_transcript.py): Tự nén `subtitles.srt` / Whisper JSON thành `segments_compact.txt` kín khít **Zero-Gap** (giảm 85–95% token).
   - [`assets/shared_catalog.json`](../../assets/shared_catalog.json): Danh bạ SFX/Icon/Template nhẹ (~4 KB) để tra cứu không cần quét file media thô *(B-roll video thật vẫn tuân thủ cách ly tuyệt đối theo từng tập)*.
   - [`src/payload_validator.py`](../../src/payload_validator.py): Khóa **Zero-Gap Timeline**, **cảnh tĩnh `≤ 20s`**, **chống tràn chữ đa ngôn ngữ** (`vi`/`pl`/`de`: title `≤ 55`, node `≤ 28`; `ja`: title `≤ 26`, node `≤ 14`) và `get_channel_bgm_fingerprint()`.
   - [`src/plan_delta.py`](../../src/plan_delta.py): Vá cục bộ `summary` / `apply` khi sửa 1–3 cảnh; `studio_pipeline.py gate-plan` tự nhận `verify_sheets/blind_qa_cache.json` để chạy `--incremental` (chỉ soi lại shot vừa sửa).
2. **Tăng tốc đồ họa Web (`src/web_graphics.py`):**
   - Mặc định tái sử dụng Chromium nền (`use_browser_pool=True`) và chụp nhanh qua CDP JPEG q=96 cho biểu đồ nền đục (`capture_mode="auto"`), giữ PNG chỉ khi cần kênh alpha (`transparent_overlay`).
3. **Bộ Lọc Đạo Diễn Hình Ảnh & Bảng Màu Báo Chí (`src/visual_style_router.py`):**
   - **0–15s đầu (Hook) & câu kể bối cảnh:** Ưu tiên B-roll quay thật (tối đa 1 thẻ số liệu `editorial_overlay_card` trong suốt nếu có con số đắt giá).
   - **Xu hướng theo thời gian (`≥ 2` mốc năm/số liệu):** Dùng `editorial_motion_story` tối giản chuẩn *The Economist* (**Rule of One**: đúng 1 điểm bước ngoặt không viền, nhiều khoảng thở).
   - **So sánh 2 phe / Trước–Sau:** `metric_comparison`; **ảnh tư liệu lịch sử:** `living_dossier_card`; **chuỗi cơ chế nhân–quả 3 bước:** `causal_flow_diagram`.
   - **Chống ngợp & đúng tông kênh:** Không xếp 2 cảnh đồ họa toàn màn hình liên tiếp trên kênh Video-First (trần đồ họa toàn màn hình `≤ 30%`). Kênh phân tích/kinh tế/tài chính dùng `Editorial Paper` (`#F4EFE6`); kênh nghe ngủ vũ trụ (`kosmos_nauka_pl`, `kosmos_wissen_de`) giữ nền đêm dịu mắt `cosmos_deep_card`.
4. **Xuất OpenTimelineIO (`.otio`) (`src/timeline_ir.py`):**
   - Mỗi lần chạy `studio_pipeline.py build` tự động xuất `timeline.otio` (tương thích DaVinci Resolve, Premiere Pro, Remotion) và `timeline_props.json` ngay trong thư mục tập.

---

## 4. Vận Hành Tự Động 2 Tầng (Zero-Touch Smart Autopilot: YouTube API + Playwright CDP)

Hệ thống vận hành khép kín qua 1 lệnh thống nhất `studio_pipeline.py autopilot` (hoặc `tools/run_full_autopilot.cmd`, hỗ trợ cài lịch chạy nền qua `tools/install_autopilot_schedule.ps1 -Action install`):

1. **Vòng lặp khép kín (`engagement_copilot.py full-cycle`):**
   - `reconcile-live`: Đối soát trạng thái sống trên YouTube qua `yt-dlp`, tự reset video bị xóa và nâng cấp video đã lên sóng.
   - **Tầng 1 (Kênh có OAuth API & còn Quota ngày):** Tự động upload `MP4 + Thumbnail + SRT`, hẹn giờ vàng `Scheduled`, đồng bộ & trả lời bình luận bản địa qua YouTube Data API v3.
   - **Tầng 2 (Kênh chưa có OAuth hoặc chạm trần Quota Google):** Tự động chuyển sang [`src/studio_cdp_uploader.py`](../../src/studio_cdp_uploader.py) (Playwright CDP hoặc Profile cô lập `data/browser_profiles/<channel_id>/`) dùng chung 100% tường lửa chống trùng/sai kênh của `publish_hub.db`; quét bình luận qua `yt-dlp`, tự động chuyển bình luận yêu cầu chủ đề (`topic_request` có `>= 2` likes) thành ý tưởng trong `ideas` DB (`promote_comment_to_channel_idea`), và tự động trả lời qua Studio Inbox.
   - `ctr-refresh` ([`src/ctr_title_refresher.py`](../../src/ctr_title_refresher.py)): Tự động kiểm tra video dài `16:9` đã lên sóng `48h–14 ngày`; nếu Impressions `>= 250` nhưng `CTR < 3.8%` (hoặc nghẽn view `< 35%` trung vị kênh sau `72h`) trong khi tỷ lệ giữ chân khỏe (`>= 28%`), tự xoay sang phương án `title_options` A/B chưa thử tốt nhất qua YouTube Data API v3 hoặc Playwright CDP Studio (giãn cách `72h`, tối đa `2` lần/video, tự hoàn tác nếu CTR giảm).
   - `decide-production`: Kiểm tra đường băng tồn kho & chủ đề nóng, ghi hàng chờ sản xuất vào `data/autopilot_production_queue.json`.
2. **Đăng nhập 1 lần cho kênh chưa có API:** Chạy `tools/login_studio_browser.cmd` (hoặc `studio_cdp_uploader.py login-profile --channel <id>`). Hệ thống tuyệt đối không tự vượt màn hình đăng nhập/CAPTCHA/2FA; nếu gặp cổng xác thực sẽ trả về `browser_login_required` để người dùng đăng nhập 1 lần duy nhất trên cửa sổ hiển thị.
