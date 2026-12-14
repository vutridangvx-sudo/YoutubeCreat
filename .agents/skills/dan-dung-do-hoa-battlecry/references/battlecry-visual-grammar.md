# Giải Phẫu Ngôn Ngữ Dựng Hình `@battlecry.khampha`

Dữ liệu rút trích trực tiếp từ các frame thực tế & phép đo FFmpeg trên 3 video Outlier:
- `_uR4tKh8KIA` — *JAPAN'S ECONOMY DROPS OUT OF THE WORLD'S TOP 5* (`190,000` views, `15:33`)
- `RmILUsnRuYc` — *326 KP The Bangladesh Uprising 2* (`202,000` views, `12:36`, `174.2 wpm`)
- `lwOfQ_oChu8` — *NHỮNG ĐẠI GIA "GIÀU NHẤT" CHÂU ÂU ĐỒNG LOẠT TỪ CHỐI GIA NHẬP EU* (`124,000` views, `14:36`)

---

## 1. Đo Đạc Nhịp Cắt & Phân Bổ Lớp Hình (`teardown_metrics.json`)

| Video | Thời lượng | Nhịp Hook `0–30s` (gồm 9s intro gốc) | Nhịp B-roll thuần `02:00–06:00` | Cơ chế giảm cắt trên Bảng Dossier |
|---|---:|---|---|---|
| `RmILUsnRuYc` | `756s` | `7 cuts`, avg `3.75s/shot` (sau 9s intro: `1.5–3.0s/shot`) | `8.0 cuts/min`, median `3.04s` | Đồ họa hóa đơn trừ dần (`02:54`), cột 3 bậc (`02:15`, `04:39`), ảnh+số (`01:55`) |
| `lwOfQ_oChu8` | `876s` | `6 cuts`, avg `4.29s/shot` (`0.7–3.9s` sau intro + map build-up `2s/step`) | `10.7 cuts/min`, median `3.87s` | Bản đồ tiến trình bật từng vùng theo nhịp 2 giây (`00:26–00:38`) |
| `_uR4tKh8KIA` | `933s` | `9s` bản đồ chứng khoán Nhật + `13s` phố Tokyo/Osaka + `5s` băng VHS | `1.5 cuts/min` (hard cut), nhưng **12+ lần đổi lớp nội dung trên bảng giấy** | Giữ nền giấy `#E4DDD0` liên tục, trượt/hiện dần thẻ ảnh, mũi tên nối & bullet mỗi `3–6s` |

### Kết luận dựng cho hệ thống `D:\social-video-pipeline`:
- Với kênh có quy tắc `max_single_cut_sec <= 5.5s` (`hokai_keizai_jp`), **không giữ 1 clip tĩnh > 5.5s**. Thay vì render 1 video bảng dossier dài 30 giây, tách thành **chuỗi 3–5 shot liên hoàn `3.0–5.0s`** hoặc xen kẽ giữa B-roll (`2.5–4.0s`) và thẻ đồ họa (`3.5–5.0s`).

---

## 2. Phân Tích Sâu 9 Mẫu Đồ Họa Quan Sát Được

### Mẫu 1: Polaroid Tư Liệu + Số Liệu Hero (`RmIL` `01:55`, `03:47`; `_uR4` `02:51`, `04:06`)
- **Bố cục:** 45% bên trái là khung ảnh Polaroid viền trắng dày, có bóng đổ mềm và nhãn pill đỏ nhỏ góc trên (`Tư liệu` hoặc tag chủ đề) + dải chú thích 1 dòng dưới đáy ảnh. 55% bên phải đặt tiêu đề ruy-băng đen/đỏ + 1 con số khổng lồ (`12.500`, `2%`, `>250% GDP`) + 1 dòng phụ.
- **Nhịp chuyển động:** Khung ảnh trượt nhẹ từ trái vào (`0.4s`), con số nảy/đếm số (`count-up`) đúng lúc lời đọc chạm tới con số.

### Mẫu 2: Biểu Đồ Bậc Thang & Thác Trừ Tiền Lương (`RmIL` `02:15`, `02:54`, `04:39`)
- **Bậc thang 3 màu (`02:15`, `04:39`):** Cột xám/chì (mốc cũ `12.500` / `×1`) -> Cột xanh dương/cam (đề xuất/trung gian `15.000` / `×1,5`) -> Cột đỏ thẫm (yêu cầu/thực tế sốc `30.000` / `×2`). Nhãn số gắn **trực tiếp trên đầu cột**, không nhồi lưới tọa độ rối mắt.
- **Thác trừ dọc + ảnh ghép (`02:54`):** Bên trái là 1 thanh dọc màu ngọc bích đại diện tổng thu nhập (`17.000`), cắt bớt từng khúc màu cam (`-6.000`) và đỏ (`-2.300`) kèm 2 khung ảnh thực tế tương ứng bên phải + pill biểu tượng khoản chi ở dưới. Cực kỳ trực quan cho khán giả phổ thông và lớn tuổi.

### Mẫu 3: Ma Trận 2 Cột "Lựa Chọn Tiến Thoái Lưỡng Nan" (`_uR4` `04:18 -> 04:31`)
- **Bố cục:** Hai cột song song với header dải đỏ/xám tương phản (`NẾU TĂNG LÃI SUẤT QUÁ MẠNH` vs `NẾU GIỮ LÃI SUẤT THẤP`), bên dưới mỗi cột là 2 thẻ nền trắng/tối có dấu gạch đầu dòng đậm, phần trống bên dưới đặt biểu đồ/ảnh tiền tệ neo thực tế (`USD/JPY 154.27`).
- **Hiệu ứng tiết lộ:** Hiện trọn Cột Trái trong beat 1 (`3.5–4.5s`), sau đó mở tiếp Cột Phải trong beat 2 để khán giả đọc từng vế mà không bị ngợp chữ.

### Mẫu 4: Sơ Đồ Nhân–Quả Hai Thực Thể Có Đường Nối (`_uR4` `03:41 -> 03:53`, `05:08`)
- **Bố cục:** Thẻ ảnh Thực thể A bên trái (kèm tag `#THẾ KẸT CỦA BOJ`), thẻ ảnh Thực thể B bên phải (chân dung lãnh đạo/cơ quan), nối giữa bằng mũi tên đứt nét đỏ và **1 dòng câu hỏi luận điểm in đậm chạy ngang đáy khung**.

### Mẫu 5: Donut Tối Giản Ghép Khung Video Thực Tế (`_uR4` `04:43`)
- **Bố cục:** Chia đôi màn hình 40/60. Trái là vòng Donut dày chỉ 2 mảng (Đỏ đất/Hổ phách chiếm `~30%`, phần còn lại màu xám nhạt) đặt số ngay tâm vòng tròn. Phải là khung B-roll quay thật đóng viền trắng sắc nét.

### Mẫu 6: Bản Đồ Vector Tối Tiến Trình (`lwOfQ` `00:20–00:38`, `04:37`; `RmIL` `06:34`, `07:20`, `08:53`)
- **Bảng màu bản đồ:** Nền biển `#141D26`–`#1B1E23`, lục địa `#C8BCA6` (vàng cát ấm) hoặc `#2E3742` (xám chì tối), quốc gia trọng tâm tô đậm (`#C84B31` đỏ đất, `#2E6BE6` xanh EU, `#D8A23A` hổ phách).
- **Kỹ thuật tạo chiều sâu:** Gắn thêm **1 thanh tỷ lệ ngang nhỏ**, **1 Polaroid ảnh tư liệu gài góc**, và **1 bản đồ thế giới thu nhỏ góc dưới trái** giúp người xem định vị ngay ngữ cảnh địa lý. Tuyệt đối **tô sáng từng quốc gia đúng giây thoại nhắc tới**.

### Mẫu 7: Tờ Lịch Xé Ngày & Đường Timeline Minimalist (`RmIL` `00:36–00:38`, `lwOfQ` `02:11`)
- Hoặc phóng to 1 **thẻ lịch ngày** sắc nét bên cạnh dòng tiêu đề ngắn, hoặc đặt **1 đường kẻ ngang trắng/vàng tối giản (`1951`)** nổi trên nền video tư liệu đen-trắng làm mờ tối.

### Mẫu 8: Bộ Ba Khung Ảnh Triptych (`_uR4` `03:29`)
- 3 thẻ ảnh đứng ngang hàng minh họa 3 mặt trận áp lực (ví dụ: Giá thực phẩm | Giá gạo | Giá năng lượng) + 1 thanh chữ kết luận chung chạy dưới 3 ảnh.

### Mẫu 9: Split-Screen Thực Địa 50/50 + Giá/Số Liệu Gắn Góc (`RmIL` `03:28`)
- Hai đoạn B-roll chạy song song trái/phải với thẻ cờ/tên quốc gia nhỏ ở mép trên và **con số chênh lệch kích thước cực lớn màu vàng (`33.000 - 34.000`)** ghim góc dưới bên trái.
