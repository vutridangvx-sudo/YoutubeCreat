# SVP YouTube Studio Publisher & Autofill (Local Chrome Extension)

Chrome Extension nội bộ (Manifest V3, 100% mã nguồn thuần không thư viện ngoài, không gửi dữ liệu ra internet) kết nối trực tiếp với `D:\social-video-pipeline`.

## 1. Cách Cài Đặt Vào Chrome / Edge / Brave (Chỉ Làm 1 Lần — 20 Giây)

1. Mở trình duyệt của kênh, gõ lên thanh địa chỉ: `chrome://extensions` (hoặc `edge://extensions`).
2. Bật công tắc **Developer mode (Chế độ dành cho nhà phát triển)** ở góc trên bên phải.
3. Bấm **Load unpacked (Tải tiện ích đã giải nén)** và chọn đúng thư mục:
   `D:\social-video-pipeline\tools\yt_studio_autofill_ext`
4. Bấm biểu tượng mảnh ghép trên thanh công cụ Chrome → **Ghim (Pin)** tiện ích **SVP YouTube Studio Publisher & Autofill**.

> **Mẹo dùng đa kênh an toàn:** Nếu mỗi kênh YouTube của bạn đặt trên một **Chrome Profile riêng**, bạn chỉ cần `Load unpacked` thư mục này vào từng Profile. Extension chỉ giao tiếp với `http://127.0.0.1:8787` trên máy bạn và trang `https://studio.youtube.com` khi chính tay bạn bấm nút.

---

## 2. Hai Chế Độ Vận Hành

### Chế độ A — Đồng bộ trực tiếp với Web Dashboard Quản Lý (`Khuyên dùng`)
Chạy lệnh bật Publish Hub trên PowerShell:
```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" publish-hub serve --open-browser
```
- Mở `http://127.0.0.1:8787` để xem toàn bộ các kênh, lọc tập đã có MP4, xem ảnh bìa, chọn phương án Tiêu đề `#1 / #2 / #3`, bấm **Upload ngầm qua YouTube Data API v3** hoặc bấm **`↗ Ghim & Mở YouTube Studio`**.
- Trên trang `https://studio.youtube.com`, bấm mở Extension (hoặc bấm nút **`◫ Side Panel`** để ghim cố định sang cạnh phải màn hình):
  1. Copy nhanh đường dẫn `📹 MP4 Path` / `🖼 Thumb Path` / `💬 SRT Path` để dán (`Ctrl+V` → `Enter`) thẳng vào cửa sổ chọn file Windows trong 1 giây.
  2. Bấm **`⚡ Tự Điền Title + Mô Tả + Kids + Tags Vào Studio`** để điền sạch toàn bộ form.
  3. Chuyển sang tab **`2. Cột Phải & Quiz`** để copy 1 chạm từng câu hỏi/đáp án **Câu đố vui (`Video Quizzes`)**, **Thẻ `(i)`**, xem khung **End Screen** và **Khung giờ vàng thị trường đích quy đổi giờ VN (`UTC+7`)**.
  4. Chuyển sang tab **`3. Lưu DB & MXH`** → bấm **`✅ Bắt Link Từ Tab Studio & Lưu Về Pipeline`** để tự động lưu `youtube_url` vào cả `data/publish_hub.db` lẫn `data/<channel_id>.db`!

### Chế độ B — Không cần bật Server (`Offline JSON`)
- Mở Extension → bấm **`📂 Nạp JSON lẻ`** → chọn thẳng file `script_plan.json` hoặc `publish_bundle.json` trong thư mục tập là dùng được ngay lập tức 100% tính năng tự điền và copy Quiz/Tags.
