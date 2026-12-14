# Cài đặt / tích hợp Antigravity, DangContent

Theo tài liệu Google Antigravity https://antigravity.google/docs/skills, thư mục workspace là `.agents/skills/`; bản cũ có thể đọc `.agent/skills/`. Global: `~/.gemini/config/skills/`. Giải nén `skill.zip` vào `.agents/skills/` để có `.agents/skills/reference-video-director/SKILL.md`. Từ CLI đang mở, `/skills reload` hoặc mở hội thoại mới. App/CLI có thể gọi `/reference-video-director` trực tiếp. Nếu slash command không xuất hiện, kiểm tra đúng folder và phiên bản, không tạo hai bản cạnh tranh.

Windows PowerShell, đứng tại root repo DangContent:
```powershell
New-Item -ItemType Directory -Force .agents\skills | Out-Null
Expand-Archive -LiteralPath "$HOME\Downloads\skill.zip" -DestinationPath .agents\skills
```
Nếu đã cài phiên bản cũ, sao lưu thư mục cũ trước khi cập nhật, tránh ghi đè tự động. Kiểm tra `python --version`, `ffmpeg -version`, `ffprobe -version`; cài từ nguồn tin cậy theo quyền người dùng nếu cần. Script Python stdlib; FFmpeg/ffprobe ở PATH. Agent dùng đường dẫn tuyệt đối tới script khi chạy từ project root.

## Prompt thử lần đầu
```
/reference-video-director
MODE=EXTRACT
REFERENCE=https://www.youtube.com/watch?v=Q0Q_LA0QQOE
Phân tích video thật bằng cách được phép. Nếu không thể quan sát video, báo REFERENCE_BLOCKED và yêu cầu file hợp lệ. Tạo style-profile có timestamp, bảng nhịp, typography, đồ họa, biểu đồ và storyboard-patterns. Không tải trái phép, không dùng lại tài sản gốc, không đăng.
```
Sau khi có profile VERIFIED:
```
/reference-video-director
MODE=PRODUCE
PROFILE=<duong-dan-profile-da-kiem-chung>
TOPIC=<chu-de-moi>
MARKET=JP
LANGUAGE=ja-JP
COST_LIMIT=0
Tạo kịch bản gốc, VO, shot plan, săn footage có quyền, tự dựng graphics, render nháp 60s để QA trước khi mở rộng. Không upload.
```

## Điều phối trong repo hiện có
- Đọc README, cấu hình, package.json/pyproject và entrypoint. Lập bảng module thật cho research, script, voice/TTS, media search, graphics, render, QA; không đoán. Chỉ dùng tool đã xác nhận có quyền. Nếu thiếu subagent, agent chính thực hiện tuần tự với artifact tương tự. Không bắt buộc dùng dịch vụ trả phí.
- Tách worker theo nhiệm vụ có input/output cố định, không cho nhiều worker sửa cùng file: reference analyst → script & fact checker → VO aligner → visual director → footage hunter + rights reviewer song song graphics → render operator → QA reviewer. Agent chính hợp nhất JSON, kiểm chứng ID và artifact. Có thể song song các shot độc lập, checkpoint mỗi batch. Không thay file nguồn khi repair.
- Dùng TTS/renderer hiện có khi có, không tự sửa engine hay tích hợp API không tồn tại. Nếu người dùng đồng ý chỉnh repo, làm trên branch riêng, có rollback và test. Giữ job data để resume mà không tải/generate lại asset đã duyệt và còn quyền. Cache theo hash + license + input version.
- Không ghi dữ liệu cá nhân, API key, nội dung có quyền hạn chế vào repo công khai. Không tự push, merge, upload video hoặc dùng cloud trả phí. Chỉ báo hoàn thành khi kiểm chứng file thật.
