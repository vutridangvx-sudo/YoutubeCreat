# Thư mục Hiệu ứng Âm thanh Tài liệu (`assets/sfx/`)

Đặt các file SFX tùy biến (`.wav` hoặc `.mp3`, khuyến nghị 48kHz stereo) vào đây nếu muốn thay thế âm thanh mặc định:

- `whoosh.wav` (hoặc `whoosh.mp3`): Âm chuyển Hồi / chuyển cảnh phân tích (`act_transition` / `title_card`).
- `pop.wav` (hoặc `pop.mp3`): Âm bật số liệu chốt / điểm nhấn biểu đồ (`highlight_point` / `punchline_text`).
- `bgm_loop.mp3` (hoặc `bgm_loop.wav`): Nhạc nền Dark-Mode Documentary lặp mượt (tùy chọn — nếu không có, hệ thống tự tổng hợp nhạc nền `editorial` 100% sạch bản quyền bằng `src/audio_mastering.py`).

**An toàn mặc định:** Nếu thư mục này chưa có file âm thanh nào, pipeline tự động dùng SFX procedural nhẹ (hoặc bỏ qua an toàn khi tắt procedural SFX) mà không bao giờ báo lỗi.
