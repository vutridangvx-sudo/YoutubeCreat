---
name: youtube-channel-manager
description: >-
  Quản lý danh mục đa kênh YouTube của D:\social-video-pipeline cho Claude: xem tổng quan mọi kênh
  (đã đăng / MP4 chờ đăng / ý tưởng / quota trụ cột), chọn kênh & tập làm tiếp, định tuyến chủ đề vào
  đúng kênh (Topic-First, routing_lock), điều phối 7 giai đoạn studio_pipeline.py kèm đúng skill dùng
  chung + skill kênh, ghi nhận đã đăng, chạy autopilot an toàn, và chế độ AUTORUN tự chạy liên tục
  từ tìm chủ đề → kịch bản → review → săn B-roll → dựng → QA → khóa sổ cho autopilot đăng. Dùng khi
  người dùng hỏi "hôm nay làm kênh nào", "tổng quan các kênh", "chủ đề này hợp kênh nào", "làm tập mới
  cho <kênh>", "đã đăng video", "lịch đăng", "chạy tự động", "autorun", hoặc khi tác vụ định kỳ gọi.
---

# YouTube Channel Manager (`youtube-channel-manager`)

Skill điều phối cấp **danh mục** (portfolio). Không chứa luật dựng/packaging — chỉ định tuyến tới đúng
lệnh CLI và đúng skill chuyên môn. Luật gốc: [`AGENTS.md`](../../../AGENTS.md) và
[`docs/studio_pipeline_blueprint.md`](../../../docs/studio_pipeline_blueprint.md).

## 0. Nguyên tắc

- **SSOT là config + CLI, không phải trí nhớ.** Danh sách kênh, trạng thái `active/standby`, thị
  trường, archetype, skill kênh, trụ cột đều đọc từ `config/channels/*.json` qua CLI. **Không** chép
  bảng kênh tĩnh vào skill/tài liệu (bảng tĩnh sẽ lệch khi thêm kênh mới).
- **Không bịa số.** Mọi con số báo cáo (đã đăng, chờ đăng, quota) phải lấy từ output lệnh chạy trong phiên.
- **Lệnh chạy chuẩn (PowerShell):** `uv run python src/studio_pipeline.py <lệnh> ...`. Bảng Rich bị cắt
  cột ở terminal hẹp → ưu tiên cờ `--json`, hoặc đặt `$env:COLUMNS=220` trước lệnh.
- **Đọc file tiếng Nhật/Ba Lan/Đức** bằng công cụ Read (UTF-8); `Get-Content` không `-Encoding UTF8` sẽ ra mojibake.
- **Hành động hướng ra ngoài** (upload YouTube, trả lời bình luận, đăng Community) cần người dùng đồng ý
  rõ ràng trong phiên, **trừ** khi họ đã bật lịch autopilot Windows (khi đó lịch + `review-policy` là sự
  cho phép thường trực; Claude không tự bật/tắt các thiết lập này).

## 1. Bảng điều khiển danh mục (Portfolio Check)

Chạy khi người dùng hỏi tổng quan / "hôm nay làm gì":

1. `validate-configs --json` → danh sách kênh, `status`, `target_market`, archetype, skill kênh, PASS/FAIL đồng bộ.
2. `inventory --all-channels --json` → `Published`, `Pending MP4`, `Ideas`, `Next Pillar`, cân bằng trụ cột.
3. Với từng kênh **active** cần soi sâu: `status --channel <id> --json` (quota trụ cột,
   `recommended_next_archetype`, nguồn đã khóa).
4. Tùy chọn: `autopilot --dry-run --json` để xem runway/đề xuất sản xuất mà **không** upload.

Báo cáo lại bằng 1 bảng gọn: `Kênh | Thị trường | Đã đăng | Chờ đăng | Ý tưởng | Trụ cột kế tiếp | Việc nên làm`,
rồi 1–3 dòng khuyến nghị.

## 2. Chọn kênh & việc làm tiếp (thứ tự ưu tiên)

1. **Config FAIL** ở `validate-configs` → sửa cấu hình trước mọi việc khác.
2. **MP4 đã render nhưng chưa đăng** → nhắc người dùng đăng / chạy `publish-sync`; không đẩy thêm tập
   mới vào kênh đang tồn nhiều MP4 (tồn kho cao = rủi ro lỗi thời chủ đề).
3. **Kênh active thiếu runway** (ít hoặc 0 MP4 chờ, ít ý tưởng) → `discover` cho kênh đó.
4. **Lệch quota trụ cột** → chọn `Next Pillar` mà `inventory`/`status` đề xuất; tôn trọng luật khóa
   nhịp/giai đoạn tăng trưởng ghi trong skill kênh.
5. Kênh **standby** chỉ làm khi người dùng chủ động yêu cầu.

## 3. Định tuyến chủ đề → kênh (Topic-First Gate)

Khi có chủ đề/URL tham chiếu mà chưa rõ kênh:

1. Lọc kênh cùng `target_market` (hoặc thị trường người dùng nhắm tới).
2. Với từng ứng viên, đọc trong config: `positioning`, `content_pillars`, và nếu có
   `routing_lock.forbidden_cross_channel_bleed` (danh sách chủ đề **thuộc kênh khác**).
3. Gắn đủ 3 nhãn: `(1) channel_id + pillar` · `(2) lý do khớp kênh` · `(3) ranh giới loại trừ kênh khác`.
   Không khớp rõ kênh nào → đánh dấu `NEW_CHANNEL_OR_SKIP`, **không ép**.
4. Kiểm chứng: `check-topic --channel <id> --topic "..." [--pillar ...] [--ref-url ...] --strict-exit`
   → `topic-audit --channel <id> --topic "..." --json`.
   - **Cổng chống trùng chủ đề 3 chốt (chặn cứng tự động tại `check-topic`, `gate-draft`, và `gate-plan`/`build`):**
     - Chặn `BLOCKED_DUPLICATE` nếu: trùng `reference_source_url`, độ trùng chủ đề `≥ 45%` với tập đã đăng / bản thảo / `script_plan.json` / ý tưởng trên kênh, trùng slug `≥ 60%`, trùng chủ thể cụ thể + góc gần `≥ 30%`, hoặc trùng nặng `≥ 55%` với kênh anh em cùng `target_market`.
     - Nếu chủ động làm phần tiếp theo / góc tiếp cận hoàn toàn mới trên cùng chủ thể cụ thể (`sim < 45%`), bắt buộc khai báo `distinct_angle_justification` (`≥ 30` ký tự) trong `script_draft.json` & `script_plan.json`.
5. Ý tưởng mượn từ thị trường khác (`VI → JA/PL/DE`...) chỉ mượn ý/hook; số liệu kiểm chứng lại từ nguồn sơ cấp.

## 4. Chạy một tập (7 giai đoạn) — lệnh ↔ skill cần nạp

Nạp **skill kênh** trước (tên ở cột `Skill` của `validate-configs`, file
`.agents/skills/<channel_skill>/SKILL.md`; kênh không có skill riêng dùng luật chung). Sau đó:

| Giai đoạn | Lệnh `studio_pipeline.py` | Skill dùng chung cần đọc |
|---|---|---|
| 0 Trạng thái | `inventory --channel <id>` → `status --channel <id> --json` | — |
| 1 Săn ngách | `discover --channel <id> [--topic/--pillar/--corridors]` | `cross-market-niche-arbitrage`, `japan-niche-hunter`, `indonesia-niche-hunter` |
| Trước khi viết | `check-topic --strict-exit` → `topic-audit` | (mục 3) |
| 2 Packaging + kịch bản | `seo-research` → viết `script_draft.json` → `gate-draft` | `youtube-packaging-director`, `script-review-director` |
| 3 Săn B-roll | `hunt --channel <id> ...` | `shot-visual-director`, `broadcast-motion-director` |
| 4 Tiền kiểm | `gate-plan --channel <id> --plan ...` | `shot-visual-director` |
| 5 Dựng | `build --channel <id> --plan ... [--ab-pack]` → `companion` | `broadcast-motion-director`, `youtube-packaging-director` |
| 6 Khóa sổ | `publish-sync --channel <id> --run-dir ...` | spec [`youtube_publish_and_companion_spec.md`](../../../docs/agent_playbooks/youtube_publish_and_companion_spec.md) |

Tham số chi tiết từng lệnh: `describe --channel <id>` hoặc `<lệnh> --help`. **Không đoán cờ.**

**Cổng review độc lập trên Claude:** "Subagent `research`" trong `AGENTS.md` = gọi công cụ Agent
(`general-purpose`, ngữ cảnh mới) với brief tự đủ: đường dẫn file cần soi, skill cần đọc
(`script-review-director` cho kịch bản; dải `START | MID | END` của `blind_verify_sheet_*.jpg` cho hình),
và định dạng kết quả (`script_review_report.md` với `Status: PASSED/FAILED`, điểm, lỗi theo mức).
Người viết không tự chấm bài của chính mình.

**Kiểm tra trực quan:** `read_file` trong luật = mở ảnh bằng công cụ Read (thumbnail, `qa_preview_sheet.jpg`,
contact sheet) trước khi bàn giao.

## 5. Sau khi người dùng báo đã đăng

1. `mark-published --channel <id> --run-slug <slug> --url <youtube_url> [--published-at <ISO>]`.
2. Đồng bộ Notion theo [`notion_and_zero_command_ops.md`](../../../docs/agent_playbooks/notion_and_zero_command_ops.md).
3. Chạy lại `inventory --channel <id>` để xác nhận số đã đăng tăng và trụ cột kế tiếp.

## 6. Hàng chờ duyệt, lịch đăng, autopilot & upload

Lệnh dưới đây là `uv run python src/youtube_publisher.py <lệnh> --json` (chi tiết: README mục 3).

1. **Xem hàng chờ:** `review-queue [--channel <id>] --json` → mỗi MP4 chưa đăng có `review.state`
   (`pending / approved / stale / rejected / not_required`), `guard_blocks`, `hard_errors`.
   `review-policy --json` cho biết kênh nào bắt buộc duyệt và kênh nào có `publish_policy.schedule` riêng.
2. **Soạn tờ duyệt:** `review-queue --write-sheets` ghi `review_sheet.md` cạnh `script_plan.json`; tóm tắt cho
   người dùng (tiêu đề đang chọn, lịch gợi ý, lỗi chặn) và mở thumbnail bằng Read.
3. **Duyệt / từ chối** chỉ khi người dùng nói rõ trong phiên cho đúng tập đó:
   `approve --plan <...> --reviewer <tên người dùng> [--title-index N] [--auto-slot | --publish-at ...]`,
   `reject --plan <...> --note "<lý do>"`. Không tự duyệt bài mình vừa soạn.
4. `stale` = MP4 hoặc metadata đã đổi sau khi duyệt → báo người dùng, không duyệt lại thay họ.
5. Lịch riêng từng kênh nằm ở `publish_policy.schedule` của JSON kênh; giờ trả về là giờ VN.

- Luôn chạy `autopilot --channel <id> --dry-run --json` trước, trình kết quả cho người dùng.
  `auto-publish` trả `awaiting_approval` và `batch-upload` liệt kê `awaiting_review` khi tập chưa được duyệt.
- Chạy thật (`autopilot` / `auto-publish` không `--dry-run`, auto-reply bình luận) chỉ khi người dùng
  đồng ý rõ cho đúng kênh đó trong phiên. Không tự đăng nhập, không nhập mật khẩu/token.

## 7. Bất biến không được vượt (chi tiết ở `AGENTS.md`)

- Cách ly nguồn theo tập (`runs/<channel_id>/<episode_slug>/sources/`), không mượn file tập/kênh khác.
- Kênh `vi`: bản đồ bắt buộc đủ Hoàng Sa & Trường Sa; kênh ngoại dùng chuẩn quốc tế theo config.
- Không dùng `--skip-compliance` / `--skip-post-qa` nếu thiếu `--emergency-override-reason` hợp lệ.
- Sửa code/config → chạy `validate-configs --strict-exit` và `garden --run-tests`, báo kết quả thật.
- Lỗi lặp lần 1–2: sửa cục bộ + ghi `WATCHING` trong `data/gardener_ledger.json`; không thêm luật mới vào `AGENTS.md`.

## 8. Chế độ AUTORUN (tự chạy end-to-end)

Phân vai: **Claude = sản xuất** (chủ đề → MP4 đã khóa sổ); **autopilot Windows task = phân phối**
(`tools/install_autopilot_schedule.ps1`: đối soát, upload theo `review-policy`/lịch kênh, bình luận,
`decide-production`). AUTORUN không tự upload; tập xong `publish_sync` sẽ nằm ở `await_upload` cho autopilot.

**Vòng lặp mỗi lần chạy** (mặc định tối đa 2 việc nặng / lần):

1. Kiểm tra `data/AUTORUN_PAUSED` (có → dừng, báo lý do). `validate-configs --strict-exit` FAIL → dừng.
2. `studio_pipeline.py autorun --json --limit 5` → danh sách `actions` (đã xếp ưu tiên: kênh ít đường băng
   trước, tập gần đích trước) + `blocked` (`needs_human`). Đọc `skills` của từng việc trước khi làm.
3. Làm việc đầu danh sách theo **giao thức giai đoạn** bên dưới, chạy đúng `commands` gợi ý.
4. Ghi sổ sau mỗi việc: `uv run python src/episode_autorun.py record --key <key> --stage <stage> --result ok|fail --note "<lỗi ngắn>"`.
   Thất bại 2 lần cùng giai đoạn → tự chuyển `needs_human`, bỏ qua ở lần sau (gỡ: `episode_autorun.py reset --key ...`).
5. Chạy lại bước 2, tiếp tục tới khi hết quota việc của lần chạy.

**Giao thức giai đoạn** (`stage` → việc Claude làm):

| stage | Việc làm | Xong khi |
|---|---|---|
| `new_episode` | Chạy `commands` (inventory/status/discover), chọn 1 chủ đề theo mục 3 (đủ 3 nhãn, `check-topic --strict-exit` PASS, `topic-audit`), tạo `runs/<id>/epNN_<slug>/` (NN = số kế tiếp của kênh), rồi làm tiếp `write_script` | có thư mục tập + chủ đề đã kiểm |
| `write_script` | Theo skill kênh + `youtube-packaging-director` + `hook-machine`: `script_draft.json` (≥3 `title_options`, hook 30s, kết 2 nhịp), `bilingual_review.md`, file `.md` tiền tố `routing_lock.script_md_prefix` nếu có; số liệu ≥2–3 nguồn độc lập | `script_draft.json` tồn tại |
| `script_review` | Agent độc lập (mục 4) chạy `script-review-director` → `script_review_report.md`. `REVISE_REQUIRED` → tác giả sửa, review lại (tối đa 2 vòng) | `Status: PASSED` + `gate-draft --autopilot` PASS |
| `hunt` | Chạy `commands`; soi 100% contact sheet bằng Read; nguồn chỉ vào `sources/` của tập | `shot_sheet.json` / `approved_sources.json` |
| `compose_plan` | `script_plan.json` theo `shot-visual-director` + `broadcast-motion-director` (`spoken_anchor`, `kinetic_overlay`, tỷ lệ archetype) | `script_plan.json` |
| `gate_plan` | `gate-plan` → Agent độc lập chấm 100% `blind_verify_sheet_*.jpg` → `verify_sheets/blind_qa_verdict.json` (kèm `plan_shots_hash`); shot FAIL → sửa qua `plan-delta` → chấm lại | `gate-plan --require-blind-qa` PASS |
| `build` | `build` (chạy nền, lâu) → Read `thumbnail_*.jpg` (Squint Test 160×90) + `qa_preview_sheet.jpg` | MP4 + `qa_report.json` passed |
| `fix_qa` | Đọc `qa_report.json`, vá đúng shot lỗi (`plan-delta`), build lại (cache giữ phần không đổi) | `qa_report.json` passed |
| `companion` | Chạy `commands` (`social_posts.md`, scaffold Short nếu kênh `required`) | `social_posts.md` |
| `publish_sync` | Chạy `commands` + đồng bộ Notion (điểm kích hoạt 2 của playbook) | tập ở `await_upload` |

**Dừng & chuyển người (ghi `--result fail` kèm lý do rõ):** cần đăng nhập/OAuth/CAPTCHA; kênh
`approval_gate: two_stage_human` chờ `approve-brief`; nghi vấn pháp lý/bản quyền/chủ quyền bản đồ; guard
chặn cứng mà sửa 2 lần không qua. **Không bao giờ** dùng `--skip-compliance`/`--skip-post-qa` trong AUTORUN.

Loại 1 kênh khỏi AUTORUN: `pipeline_profile.autorun: false` trong JSON kênh. Tạm dừng tất cả: tạo `data/AUTORUN_PAUSED`.

**Báo cáo cuối lần chạy:** ghi `data/autorun_report_latest.md` (việc đã làm theo kênh, lệnh/cổng PASS-FAIL,
đường dẫn tập, danh sách `needs_human`) và cập nhật callout Notion theo playbook nếu Notion khả dụng.

## 9. Kết thúc phiên

Tóm tắt theo kênh: việc đã làm, file/run tạo ra (đường dẫn), cổng đã PASS/FAIL, việc còn chờ người dùng
(duyệt brief, đăng video, đồng ý upload).
