# Antigravity Native 8-Stage Multi-Channel Autopilot Studio Workflow (`run_workflow`)
# End-to-End 0-Human-Approval Pipeline:
#   Stage 0-1: Channel Profile -> Discovery -> Auto-Select Best Non-Duplicate Topic
#   Stage 2:   Packaging-First Draft + Independent Script Review (Self-Heal max 2 rounds) -> `gate-draft --autopilot`
#   Stage 3-4: Visual Hunt + SigLIP 2 Match + Pre-Render Gates + Independent Blind QA (Self-Heal max 2 rounds)
#   Stage 5-6: Render MP4 + Thumbnail + SRT + Post-Render QA + Companion Kit + `publish-sync`
#   Stage 7:   `studio_pipeline.py auto-publish --fallback-cdp` (Default: Golden-Hour Scheduled via YouTube API v3 or Playwright CDP)
#
# Example Args:
#   {
#     "channel": "hokai_keizai_jp",
#     "topic_override": "",
#     "count": 1,
#     "privacy": "scheduled",
#     "min_buffer_hours": 36,
#     "dry_run_upload": false
#   }

import datetime as dt

PIPELINE_DIR = r"D:\social-video-pipeline"
UV_PYTHON = r"D:\social-video-pipeline\.venv\Scripts\python.exe"
STUDIO_CLI = rf"{PIPELINE_DIR}\src\studio_pipeline.py"

cfg = args if "args" in dir() and isinstance(args, dict) else {}
channel_id = (cfg.get("channel") or "hokai_keizai_jp").strip()
topic_override = (cfg.get("topic_override") or cfg.get("niche") or "").strip()
batch_count = max(1, min(int(cfg.get("count") or 1), 3))
privacy_mode = (cfg.get("privacy") or "scheduled").strip().lower()
min_buffer_hours = max(24, int(cfg.get("min_buffer_hours") or 36))
dry_run_upload = bool(cfg.get("dry_run_upload", False))
max_repair_rounds = max(1, min(int(cfg.get("max_repair_rounds") or 2), 3))
stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")

# ---------------------------------------------------------------------------
# Stage 0 & 1: Channel Profile -> Discovery -> Autonomous Topic Selection
# ---------------------------------------------------------------------------
phase(f"1. Autopilot Discovery & Packaging-First Ideation ({channel_id})")

ideation_schema = {
    "type": "object",
    "properties": {
        "channel_id": {"type": "string"},
        "discovery_summary": {"type": "string"},
        "approved_ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "idea_id": {"type": "integer"},
                    "pillar": {"type": "string"},
                    "headline": {"type": "string"},
                    "thesis": {"type": "string"},
                    "hook_angle": {"type": "string"},
                    "search_queries": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["slug", "idea_id", "pillar", "headline", "thesis", "hook_angle", "search_queries"],
            },
        },
    },
    "required": ["channel_id", "discovery_summary", "approved_ideas"],
}

topic_flag = f'--topic "{topic_override}"' if topic_override else ""
ideation_res = await agent(
    f"""Bạn là Giám đốc Nội dung & Packaging vận hành ở chế độ AUTOPILOT (0 chốt dừng chờ người dùng) cho kênh `{channel_id}`.
Tuân thủ tuyệt đối `docs\\studio_pipeline_blueprint.md`, `AGENTS.md`, và skill riêng của kênh `{channel_id}`.

0. Đồng bộ phản hồi khán giả & tồn kho đường băng trước khi chốt đề tài:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" autopilot --channel {channel_id} --dry-run --json`
1. Kiểm tra kiến trúc & tồn kho kênh:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" describe --channel {channel_id}`
   `& "{UV_PYTHON}" "{STUDIO_CLI}" status --channel {channel_id} --json`
2. Chạy bước săn đề tài theo `discovery_mode` của kênh:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" discover --channel {channel_id} {topic_flag}`
3. Tự động chọn {batch_count} đề tài gốc xuất sắc nhất, cân bằng trụ cột (`pillar`) và kiểm tra chống trùng bằng:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" check-topic --channel {channel_id} --topic "<topic>" --strict-exit`
4. Chạy hồ sơ tổng hợp Thị trường + Đối thủ + Comment khán giả (0 API key) để lấy dữ liệu thật cho Hook 0-30s và khoảng trống nội dung:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" market-intel --channel {channel_id} --topic "<topic>" --pillar "<pillar>"`
   Đọc `market_intel_dossier.md` vừa tạo để khóa góc khác biệt so với Top SERP và nỗi lo/câu hỏi thật từ comment khán giả.
5. Thiết kế Packaging-First theo `.agents/skills/youtube-packaging-director/SKILL.md` (3 tiêu đề A/B bổ trợ Thumbnail, overlap < 35%, không `subline` trên 16:9, không `<` `>`).
6. Đăng ký ý tưởng vào DB kênh bằng `channel_manager.py --channel {channel_id} add-idea ...` (slug dạng `{stamp}_01`).
KHÔNG hỏi ý kiến người dùng — tự chốt đề tài tốt nhất theo dữ liệu.""",
    schema=ideation_schema,
    role=f"Autopilot Strategist ({channel_id})",
)

log(f"[{ideation_res['channel_id']}] {ideation_res['discovery_summary']}")
ideas = ideation_res["approved_ideas"][:batch_count]


async def produce_and_publish_episode(idea):
    run_dir = rf"{PIPELINE_DIR}\runs\{channel_id}\{idea['slug']}"
    draft_path = rf"{run_dir}\script_draft.json"
    plan_path = rf"{run_dir}\script_plan.json"

    # -----------------------------------------------------------------------
    # Stage 2: Draft + Independent Script Review (Self-Heal max N rounds)
    # -----------------------------------------------------------------------
    draft_res = await agent(
        f"""Bạn là Biên kịch trưởng & Kiểm định Kịch bản chế độ AUTOPILOT cho kênh `{channel_id}`.
Ý tưởng #{idea['idea_id']} ({idea['pillar']}): {idea['headline']}
Luận điểm: {idea['thesis']} | Hook: {idea['hook_angle']}
Thư mục dự án cô lập: `{run_dir}`

Thực hiện 100% tự động (KHÔNG dừng chờ người dùng):
1. Đọc skill kênh tương ứng với `{channel_id}` và `.agents/skills/script-review-director/SKILL.md`.
2. Soạn đầy đủ `{draft_path}` (kèm `scenes[]`, `title_options`, `video_description`, `youtube_tags`, `thumbnail` không có `subline` trên 16:9, `video_quizzes`, `companion_posts`). Nếu kênh ngoại (`ja`/`pl`) thì tạo kèm `{run_dir}\\bilingual_review.md` để lưu hồ sơ; nếu `goc_nhin_vu` thì khởi tạo `vu_brief.json` + `editorial_article.md`.
3. Gọi Subagent `research` độc lập phản biện 5 trục và ghi `{run_dir}\\script_review_report.md`.
4. VÒNG TỰ VÁ (Self-Heal tối đa {max_repair_rounds} vòng): Nếu `script_review_report.md` chưa `Status: PASSED` hoặc `packaging_guard.py` < 80 điểm → tự sửa triệt để kịch bản/packaging và review lại.
5. Chạy cổng mở khóa tự động:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" gate-draft --channel {channel_id} --run-dir "{run_dir}" --plan "{draft_path}" --autopilot`
Nếu sau {max_repair_rounds} vòng vẫn không thể PASSED, trả về `passed=false` và nêu rõ `failure_reason` (KHÔNG bỏ qua cổng).""",
        schema={
            "type": "object",
            "properties": {
                "passed": {"type": "boolean"},
                "draft_path": {"type": "string"},
                "packaging_score": {"type": "number"},
                "failure_reason": {"type": "string"},
            },
            "required": ["passed", "draft_path"],
        },
        role=f"Autopilot Script & Gate ({idea['slug']})",
    )

    if not draft_res.get("passed"):
        log(f"[NEEDS_ATTENTION] Stage 2 failed for {idea['slug']}: {draft_res.get('failure_reason', 'unknown')}")
        return {
            "slug": idea["slug"],
            "status": "needs_attention",
            "failed_stage": "stage_2_script_gate",
            "reason": draft_res.get("failure_reason", "Script/Packaging gate failed after max repair rounds"),
        }

    # -----------------------------------------------------------------------
    # Stage 3 & 4: Visual Hunt + SigLIP 2 Match + Pre-Render Gates + Blind QA
    # -----------------------------------------------------------------------
    visual_res = await agent(
        f"""Bạn là Đạo diễn Hình ảnh chế độ AUTOPILOT cho kênh `{channel_id}`.
Thư mục dự án cô lập: `{run_dir}` (TUYỆT ĐỐI không tham chiếu nguồn từ tập khác — `project_isolation.py`).

Thực hiện 100% tự động (KHÔNG dừng chờ người dùng):
1. Săn tư liệu theo câu thoại (`shot-visual-director` + `broadcast-motion-director`):
   `& "{UV_PYTHON}" "{STUDIO_CLI}" hunt --channel {channel_id} --plan "{draft_res['draft_path']}" --out-dir "{run_dir}"`
2. Tải nguồn hợp lệ vào `{run_dir}\\sources\\`, lập chỉ mục & khớp shot bằng SigLIP 2 ONNX (`index-shots` + `match-shots`) kết hợp `read_file` soi 100% `contact_sheet*.jpg`.
3. Lập `{plan_path}` chuẩn `scenes[]` + `spoken_anchor` + `kinetic_overlay` (không `unit_grid`, không AI slop).
4. Chạy 4 cổng tiền-render + xuất ảnh mù:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" gate-plan --channel {channel_id} --plan "{plan_path}"`
5. Giao Subagent `research` độc lập soi 100% `verify_sheets\\blind_verify_sheet_*.jpg` và xuất `verify_sheets\\blind_qa_verdict.json` (kèm `plan_shots_hash`).
6. VÒNG TỰ VÁ (Self-Heal tối đa {max_repair_rounds} vòng): Nếu có shot bị `FAIL` trong Blind QA hoặc `audit-scenes` / `audit-plan` lỗi → tự thay shot sạch, chạy lại `gate-plan` và kiểm toán mù lại cho đến khi 100% PASS.
7. Chạy khóa cuối:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" gate-plan --channel {channel_id} --plan "{plan_path}" --require-blind-qa`
Nếu sau {max_repair_rounds} vòng vẫn trượt, trả về `passed=false` và `failure_reason`.""",
        schema={
            "type": "object",
            "properties": {
                "passed": {"type": "boolean"},
                "plan_path": {"type": "string"},
                "failure_reason": {"type": "string"},
            },
            "required": ["passed", "plan_path"],
        },
        role=f"Autopilot Visual & BlindQA ({idea['slug']})",
    )

    if not visual_res.get("passed"):
        log(f"[NEEDS_ATTENTION] Stage 4 failed for {idea['slug']}: {visual_res.get('failure_reason', 'unknown')}")
        return {
            "slug": idea["slug"],
            "status": "needs_attention",
            "failed_stage": "stage_4_visual_blind_qa",
            "reason": visual_res.get("failure_reason", "Visual/Blind QA failed after max repair rounds"),
        }

    # -----------------------------------------------------------------------
    # Stage 5, 6 & 7: Render -> Post-Render QA -> Publish-Sync -> Auto-Publish YouTube
    # -----------------------------------------------------------------------
    dry_flag = "--dry-run" if dry_run_upload else ""
    publish_res = await agent(
        f"""Bạn là Kỹ sư Hậu kỳ & Xuất bản Tự động (Stage 5 → Stage 7) cho kênh `{channel_id}`.
File plan: `{visual_res['plan_path']}`

Thực hiện tuần tự, KHÔNG dừng chờ người dùng:
1. Render MP4 + Thumbnail + SRT + Post-Render QA:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" build --channel {channel_id} --plan "{visual_res['plan_path']}"`
2. Dùng `read_file` kiểm tra trực quan `thumbnail_*.jpg` và `qa_preview_sheet.jpg`, đồng thời đọc `qa_report.json`.
   - Nếu `qa_report.json` báo `passed=false` (còn black/freeze frame) → dừng và trả về `status="needs_attention"`, TUYỆT ĐỐI KHÔNG upload video lỗi!
3. Xuất bộ bài đăng ngắn & đồng bộ hệ thống:
   `& "{UV_PYTHON}" "{STUDIO_CLI}" companion --channel {channel_id} --run-dir "{run_dir}" --plan "{visual_res['plan_path']}" --write-posts`
   `& "{UV_PYTHON}" "{STUDIO_CLI}" publish-sync --channel {channel_id} --run-dir "{run_dir}" --idea-id {idea['idea_id']} --pillar "{idea['pillar']}"`
4. STAGE 7 — TỰ ĐỘNG ĐẨY LÊN YOUTUBE (Hẹn giờ vàng buffer >= {min_buffer_hours}h qua API hoặc tự động fallback Playwright CDP):
   `& "{UV_PYTHON}" "{STUDIO_CLI}" auto-publish --channel {channel_id} --plan "{visual_res['plan_path']}" --privacy {privacy_mode} --min-buffer-hours {min_buffer_hours} --fallback-cdp {dry_flag} --json`
   Ghi nhận chính xác `status` (`uploaded` | `dry_run_ready` | `dry_run_cdp_ready` | `browser_login_required`), `upload_method`, `youtube_url`, `studio_url`, `scheduled_publish_at` từ kết quả JSON.""",
        schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "final_mp4": {"type": "string"},
                "thumbnail_path": {"type": "string"},
                "post_package": {"type": "string"},
                "youtube_url": {"type": "string"},
                "studio_url": {"type": "string"},
                "scheduled_publish_at": {"type": "string"},
                "notes": {"type": "string"},
            },
            "required": ["status", "final_mp4", "post_package"],
        },
        role=f"Autopilot Build & Publish ({idea['slug']})",
    )
    return {"slug": idea["slug"], **publish_res}


phase(f"2. End-to-End Autopilot Production, Self-Heal QA & YouTube Publish ({channel_id})")
outputs = await parallel(ideas, produce_and_publish_episode)
print(outputs)
