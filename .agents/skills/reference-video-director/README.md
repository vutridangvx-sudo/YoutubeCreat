# Reference Video Director — v1.0

Skill độc lập cho Google Antigravity, có thể dùng trong workspace DangContent. Đây là bộ điều phối sản xuất + công cụ cục bộ, không phải engine AI độc lập hoặc phần mềm biên tập hoàn chỉnh.

## Cài nhanh
Giải nén skill.zip vào `<workspace>/.agents/skills/` để tạo `reference-video-director/SKILL.md`. Hoặc cài global tại `~/.gemini/config/skills/`. CLI: `/skills reload` hoặc mở hội thoại mới. Xem `references/integration.md` để lấy lệnh Windows và ví dụ prompt. Tài liệu chính thức: https://antigravity.google/docs/skills.

Gọi `/reference-video-director` rồi đưa URL/file mẫu, sau đó yêu cầu EXTRACT hoặc PRODUCE. Skill không tự đăng. Python 3.10+ và FFmpeg/ffprobe cần có trong PATH để chạy công cụ local. API stock, vision, TTS và renderer nâng cao phụ thuộc môi trường Agent, không được đóng gói trong ZIP.

## Tình trạng kiểm thử v1.0
- Đã chạy self-test trên môi trường Linux với Python và FFmpeg: manifest/timeline hợp lệ, chặn 10 trường hợp lỗi (quyền UNKNOWN, thiếu evidence, hash sai, đoạn chưa xem, dependency cycle, quyền hết hạn, gap, điểm thấp, chưa review, source out of bounds), tách cảnh/ảnh JPEG, render preview 2s có video/audio.
- Chưa chạy trên PC Windows/Antigravity của người dùng hoặc tích hợp code thật DangContent. Chưa xác minh hình ảnh, tên kênh, typography, palette hay nhịp dựng của video Q0Q_LA0QQOE vì trình web không mở được nội dung. Mẫu profile là REFERENCE_BLOCKED. Không dùng làm style DNA thật trước khi agent quan sát và kiểm chứng.
- Script chỉ kiểm dữ liệu khai báo, file, hash, timing, stream; không chứng nhận bản quyền, chất lượng hình ảnh hoặc khả năng kiếm tiền. Preview chỉ cut-only, không có motion graphics/captions/music mix. Các hướng dẫn điều phối yêu cầu agent dùng engine nâng cao có sẵn cho các chức năng này.
