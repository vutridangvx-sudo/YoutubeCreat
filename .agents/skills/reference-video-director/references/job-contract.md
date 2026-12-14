# Job contract (schema v1)

Tạo job riêng trong workspace, không ghi output vào thư mục skill. Tất cả đường dẫn trong JSON là file tương đối dưới job root, không chứa URL thay cho file hoặc path traversal. Mọi ID duy nhất. Timestamp giây finite, start inclusive, end exclusive. Mẫu JSON trong `assets/templates/` là skeleton, không phải evidence thực.

```
jobs/<id>/
  brief.json / state.json / decisions.md
  reference/scene-index.json / style-profile.json / reference-log.json
  script.md / claims.json / narration.wav
  shot-list.json / candidates.json / assets.json / timeline.json
  assets/ / evidence/ / data/ / graphics-src/
  renders/preview.mp4 / renders/master.mp4
  qa-report.json / credits.md / blocked.md
```

**assets.json**: `{ "assets": [...] }`. Mỗi asset: `id`, `kind` (video,image,audio,font,data,graphic,other), `path`, `sha256`, `source_url` (URL thực hoặc `local:`), `creator`, `rights` gồm `status`, `license`, `license_url`, `checked_at`, `commercial`, `adaptation`, `download`, `distribution`, `third_party_clearance`, `evidence_path`, `attribution_required`, `credit`. Mọi flag commercial/adaptation/download/distribution true cho pipeline mặc định (nếu chỉ dùng nguyên trạng có quy định khác thì xin duyệt cách xử lý trước, không bypass). `third_party_clearance`: `cleared` hoặc `not_applicable`, chỉ sau khi đánh giá. Nếu có expiry ghi `expires_at` ISO YYYY-MM-DD; nếu hết hạn chặn. `depends_on` là danh sách asset ID upstream. Với video khai báo `duration_s`, `viewed_ranges` các cặp `[in,out]` đã xem. Hash và license bằng chứng phải là file thật, không phải placeholder. Validator không xác định giấy phép thực; human/agent review bắt buộc.

**shot-list.json**: `{ "shots": [...] }`, mỗi shot có `id`, `start_s`, `end_s`, `narration`, `visual_job`, `subject`, `action`, `context`, `visual_mode`, `queries`, `fallback`. `visual_mode` là evidence/illustrative/original_graphic. Không để shot không có chủ đích thị giác.

**timeline.json**: `{ "duration_s": ..., "fps": 30, "width": 1920, "height":1080, "narration_asset_id":"...", "shots":[...], "extra_asset_ids":[] }`. Mỗi shot `shot_id`, `start_s`, `end_s`, `asset_id`, `source_in_s`, `source_out_s`, `semantic_score`, `reviewed_visual` (true khi xem thực), `visual_evidence` (mô tả hoặc file timestamp). Với ảnh, in/out không bắt buộc. Với video, đoạn nguồn phải bằng thời lượng shot (preview không hỗ trợ time-remapping); phạm vi nằm trong viewed_ranges. Mọi shot full-frame phủ liên tục 0–duration, sai số <= một frame. `extra_asset_ids` liệt kê các layer khác dùng bởi renderer nâng cao (nhạc, overlay, SFX, etc.). Dùng renderer nâng cao nếu có layer phụ, không âm thầm bỏ chúng trong preview cut-only. `narration_asset_id` phải là audio hợp lệ, tổng thời lượng khớp trong dung sai. Kịch bản → shot-list → timeline giữ ID và mốc thời gian.

**State & QA**: `state.json` gồm job_id, mode, status, timestamp, completed artifacts, next_action, blocked_reasons, iterations, profile_version. `qa-report.json` ghi gate, reviewer, issue có shot_id/timestamp, bằng chứng (ảnh/frame/đo), action, recheck. Credits tổng hợp tài sản cần ghi công; nếu bằng chứng license không cung cấp quyền, không render.

**Renderer**: `render_preview.py` hỗ trợ ảnh/clip full-frame đã duyệt và audio narration, 16:9 hoặc kích thước chẵn, chuyển cut, letterbox, tắt tiếng footage; chart/graphics phải render trước thành ảnh/video. Không hỗ trợ layer phụ, transitions phức tạp, mix nhạc, captions, hiệu ứng camera. Nếu cần các tính năng đó, chọn renderer đã có hoặc triển khai adapter và QA thực.
