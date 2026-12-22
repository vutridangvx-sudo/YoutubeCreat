# Studio Pipeline Blueprint (`D:\social-video-pipeline`)

> Tài liệu Nguồn Chân Lý Duy Nhất (SSOT) cho luồng sản xuất đa kênh tại `D:\social-video-pipeline`, phân tách rạch ròi **Phần Dùng Chung (Shared Core)** và **Phần Riêng Từng Kênh (Channel-Specific)**.

---

## 1. Sơ Đồ Luồng Sản Xuất Chuẩn 7 Giai Đoạn (End-to-End)

```mermaid
flowchart LR
    S0["Stage 0: Status & Rotation\n(channel_manager status)"] --> S1["Stage 1: Discovery / Ideation\n(discover theo discovery_mode)"]
    S1 --> S2["Stage 2: Packaging-First & Draft\n(youtube-packaging-director + gate-draft\n+ Approval Gate + Notion 'Đang làm')"]
    S2 --> S3["Stage 3: Visual Direction & Hunt\n(shot-visual-director + broadcast-motion-director\n+ sources/ cô lập từng tập)"]
    S3 --> S4["Stage 4: Pre-Render Gates & Blind QA\n(audit-scenes + audit-plan + packaging_guard\n+ Subagent soi 100% blind_verify_sheet)"]
    S4 --> S5["Stage 5: Render & Packaging\n(video_builder + _cache + playwright_thumbnail\n+ CapCut nếu bật + post_render_qa)"]
    S5 --> S6["Stage 6: Visual QA, Registry & Notion\n(read_file thumbnail/QA + register-run\n+ sync_studio_status + Notion 'Đã render')"]
```

---

## 2. Phân Tách Dùng Chung (`Shared Core`) vs Riêng Từng Kênh (`Channel-Specific`)

### A. Phần Dùng Chung Toàn Studio (`Shared Core`)

| Công đoạn / Lớp | Module & Skill chuẩn | Chức năng duy nhất |
| :--- | :--- | :--- |
| **Điều phối, kiểm tra đồng bộ & Gardener** | `src/studio_pipeline.py`, `src/codebase_gardener.py`, `workflow.py`, `AGENTS.md`, `docs/agent_playbooks/youtube_publish_and_companion_spec.md`, `docs/agent_playbooks/notion_and_zero_command_ops.md` | 1 CLI thống nhất `--channel <id> <stage>`, `validate-configs --strict-exit` & `garden --run-tests` (chống AI Slop, Rule Bloat, giữ `AGENTS.md` ≤ 18.5 KB) |
| **Săn ngách & trích DNA đối thủ** | `niche_arbitrage_scanner.py`, `channel_skill_extractor.py`, `research_intel.py`, `trend_forecaster.py`, `telegram_ingestor.py`<br>*Skills:* `cross-market-niche-arbitrage`, `japan-niche-hunter`, `indonesia-niche-hunter`, `channel-to-skill-extractor`, `breakout-detector`, `hook-machine` | Quét outlier xuyên biên giới, kiểm tra auto-dub, phân tích Winner vs Loser, truy vết video bước ngoặt (rolling median), xây Hook Rubric thực chứng, gom lưới Thumbnail & Reels/Shorts |
| **Packaging CTR, SEO & Review kịch bản** | `youtube_seo_intel.py`, `packaging_guard.py`, `playwright_thumbnail.py`, `thumbnail_builder.py`, `youtube_metadata.py`, `companion_kit.py`, `compliance_guard.py`, `ja_reading_audit.py`, `fiction_guard.py`, `story_package_adapter.py`, `hokai_household_sim.py`<br>*Skills:* `youtube-packaging-director`, `script-review-director` | Quét từ khóa YouTube Autocomplete, giải phẫu tiêu đề/SEO đối thủ & lọc `youtube_tags` an toàn, thiết kế Packaging-First, tách vai Tiêu đề ↔ Thumbnail (< 35% trùng), bỏ `subline` trên 16:9, chặn `<` `>`, kiểm định & xuất Danh mục YouTube (`youtube_category` ID 27/28) + 5 thông số cột phải YouTube Studio (`publish_schedule`, `subtitles.srt`, `end_screen`, `info_cards` ≤ 30 ký tự, `video_quizzes` ≤ 80/500 ký tự), kiểm định đọc Kanji (`ja_reading_audit`), truyện hư cấu gốc, mô phỏng tài chính hộ gia đình đa thị trường (`hokai_household_sim`), xuất bộ bài đăng ngắn (`social_posts.md`) & phễu Teaser Short `9:16` (`Related Video`), Subagent phản biện 5 trục (`script_review_report.md` = `PASSED`), render Playwright A/B/C |
| **Đạo diễn hình ảnh & Đồ họa** | `shot_asset_hunter.py`, `media_ingest.py`, `open_video_fallback.py`, `visual_matcher.py`, `visual_style_router.py`, `graphics_guard.py`, `editorial_graphics.py`, `doc_renderer.py`, `map_animator.py`, `web_graphics.py`, `remotion_renderer.py`, `rust_render_bridge.py`, `depth_parallax.py`, `tactical_graphics.py`, `subscribe_badge.py`<br>*Skills:* `shot-visual-director`, `broadcast-motion-director` | Bóc shot ≤ 5.5s, săn B-roll đa nguồn, soi `contact_sheet`, khóa `spoken_anchor`, kiểm toán mù 3-frame, chống AI slop & `unit_grid`, render đồ họa native Rust (`rust_render_core`) có fallback Playwright, nút đăng ký nổi góc màn hình |
| **An toàn, Cách ly & Hậu kỳ** | `project_isolation.py`, `compliance_guard.py`, `video_builder.py`, `incremental_cache.py`, `audio_mastering.py`, `aivis_tts.py`, `word_aligner.py`, `post_render_qa.py`, `capcut_deployer.py`, `channel_manager.py`, `youtube_publisher.py`, `publish_coordinator.py`, `publish_review_queue.py`, `publish_dashboard_ui.py`, `studio_cdp_uploader.py`, `engagement_copilot.py`, `comment_hub.py`, `ctr_title_refresher.py`, `youtube_analytics_ro.py`, `episode_autorun.py` | Chống rò rỉ B-roll chéo tập, chủ quyền bản đồ theo thị trường, render + patch cache `_cache\`, hậu kiểm FFmpeg `blackdetect`/`freezedetect`, khóa sổ SQLite, điều phối transport seam (`OAuth`/`CDP`/`Fake`), hàng đợi duyệt xuất bản người thật, tự động hóa upload, xoay tiêu đề CTR an toàn & đồng bộ Notion |

### B. Phần Riêng Từng Kênh (`Channel-Specific`)

Mỗi kênh chỉ lưu cấu hình riêng tại **2 vị trí**:
1. `config/channels/<channel_id>.json` (cùng 1 schema chuẩn gồm `compliance_policy.production_archetype`, `visual_and_editing_rules`, `voice_and_style`, `pipeline_profile`).
2. ` .agents/skills/<channel_skill>/SKILL.md` (chỉ chứa DNA biên tập, ngôi xưng, bút pháp, ranh giới pháp lý riêng thị trường — không lặp lại luật dùng chung).

---

## 3. Bảng Đối Chiếu 14 Kênh Hiện Tại

| Channel ID | Trạng thái | Market | Archetype | Discovery Mode | Approval Gate | TTS Engine / Voice | Phụ đề (`burn L/S`) | CapCut | Skill Kênh |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `goc_nhin_vu` | **active** | `vi` | `explainer_motion_2d` | `vu_thesis` | `two_stage_human` | `vieneu` / `Thanh Bình` (`0.94`) | `False / False` | `True` | `goc-nhin-cua-vu` |
| `hokai_keizai_jp` | **active** | `ja` | `editorial_commentary` | `corridor_arbitrage` | `bilingual_review` | `edge` / `ja-JP-KeitaNeural` | `True / True` (telop) | `False` | `kenh-hokai-keizai-jp` |
| `klartext_kasse_de` | **active** | `de` | `illustrated_storytelling` | `corridor_arbitrage` | `bilingual_review` | `edge` / `de-DE-ChristophNeural` | `False / True` | `False` | `kenh-klartext-kasse-de` |
| `saida_simri_ko` | **active** | `ko` | `illustrated_storytelling` | `corridor_arbitrage` | `bilingual_review` | `edge` / `ko-KR-InJoonNeural` | `False / True` | `False` | `kenh-saida-simri-ko` |
| `kosmos_nauka_pl` | **active** | `pl` | `explainer_motion_2d` | `corridor_arbitrage` | `bilingual_review` | `edge` / `pl-PL-MarekNeural` | `False / False` | `False` | `kenh-kosmos-nauka-pl` |
| `mapa_ekonomii_pl` | **active** | `pl` | `map_motion_doc` | `corridor_arbitrage` | `bilingual_review` | `edge` / `pl-PL-MarekNeural` | `False / False` | `False` | `kenh-mapa-ekonomii-pl` |
| `rozsadny_portfel_pl` | **active** | `pl` | `documentary_broll` | `corridor_arbitrage` | `bilingual_review` | `edge` / `pl-PL-MarekNeural` | `False / True` | `False` | `kenh-rozsadny-portfel-pl` |
| `kosmos_wissen_de` | standby | `de` | `explainer_motion_2d` | `corridor_arbitrage` | `bilingual_review` | `edge` / `de-DE-ChristophNeural` | `False / False` | `False` | `kenh-kosmos-wissen-de` |
| `doboku_shikumi_jp` | **active** | `ja` | `illustrated_storytelling` | `corridor_arbitrage` | `bilingual_review` | `aivis` | `True / True` (telop) | `False` | `kenh-doboku-shikumi-jp` |
| `otonano_tomoshibi_jp` | **active** | `ja` | `illustrated_storytelling` | `corridor_arbitrage` | `two_stage_human` | `aivis` / `阿井田 茂 (Calm)` (`0.92`) | `True / True` (telop Mincho) | `False` | `otonano-tomoshibi-producer` |
| `map_keizai_jp` | **active** | `ja` | `map_motion_doc` | `corridor_arbitrage` | `bilingual_review` | `aivis` | `True / True` (telop) | `False` | `kenh-map-keizai-jp` |
| `conflict_osint` | standby | `vi` | `documentary_broll` | `telegram_osint` | `auto` | `vieneu` / `Thiện Minh` | `False / False` | `True` | *(router chung)* |
| `conflict_osint_jp` | standby | `ja` | `documentary_broll` | `telegram_osint` | `bilingual_review` | `edge` / `ja-JP-KeitaNeural` | `True / True` (telop) | `False` | *(router chung)* |
| `tech_decode` | standby | `vi` | `documentary_broll` | `trend_forecast` | `auto` | `vieneu` / `Thanh Bình` | `False / False` | `True` | *(router chung)* |

*(Tất cả file script 1-tập và đời cũ đã được lưu trữ tách biệt tại `src/legacy/`.)*

---

## 4. Lệnh Chuẩn Theo Từng Giai Đoạn (`studio_pipeline.py`)

```powershell
# Kiểm tra toàn bộ cấu hình & tính đồng bộ skill:
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" validate-configs --strict-exit

# Xem phần riêng & chuỗi lệnh đầy đủ cho 1 kênh:
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" describe --channel <id>

# Giai đoạn 0–6:
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" status --channel <id> --json
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" discover --channel <id>
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" seo-research --channel <id> --topic "<tu_khoa_chu_de>"
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" gate-draft --channel <id> --run-dir "<run_dir>" --plan "<draft_json>"
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" hunt --channel <id> --plan "<draft_json>" --out-dir "<run_dir>"
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" gate-plan --channel <id> --plan "<plan_json>"
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" build --channel <id> --plan "<plan_json>"
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" companion --channel <id> --run-dir "<episode_root>" --write-posts
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" publish-sync --channel <id> --run-dir "<run_dir>"

# Quản lý tủ thành phẩm sạch theo từng kênh (`channels/<id>/`), dọn `_cache` & kiểm toán Samwise Gardener:
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" export-deliverables --all
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" clean-cache --all
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" garden --run-tests
```

---

## 5. Quy Trình 4 Bước Mở Kênh Mới (Không Tạo Drift)

1. **Tạo `config/channels/<new_id>.json`** sao chép từ kênh có cùng `production_archetype` và điền đầy đủ `pipeline_profile` + `burn_subtitles_long/short` theo thị trường (`ja` = `true`, `vi`/`pl`/khác = `false`).
2. **Tạo skill kênh mỏng** `.agents/skills/kenh-<slug>/SKILL.md` chỉ ghi định danh, ngôi xưng, bút pháp, ranh giới pháp lý và tham chiếu tới `src/studio_pipeline.py` (cấm chép lại luật dùng chung).
3. **Khởi tạo DB cô lập:** Chạy `channel_manager.py --channel <new_id> status` để tự tạo `data/<new_id>.db`.
4. **Kiểm định đồng bộ:** Chạy `studio_pipeline.py validate-configs --strict-exit` và `unittest discover -s tests` trước khi sản xuất tập đầu tiên.
