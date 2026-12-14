# Quy Chuẩn Viết Kịch Bản Thực Chứng (Chuẩn `@PSMH1437` Cho Cả Video Dài 16:9 & Short 9:16)

Tài liệu này là **khung hướng dẫn đặt bút viết (Screenwriting Playbook)** bắt buộc đọc trước khi soạn `script_draft.json` / `script_plan.json` trên mọi kênh thuộc `D:\social-video-pipeline` (`goc_nhin_vu`, `tech_decode`, `conflict_osint`). Mục tiêu là đảm bảo kịch bản sinh ra **tự nhiên như người thật kể chuyện ngay từ bản nháp đầu tiên**, thay vì viết theo quán tính LLM rồi mới vá lỗi bằng regex.

---

## 1. Quy Trình Tiền Kịch Bản 4 Bước (Bắt Buộc Làm Trước Khi Viết `scenes[]`)

Tuyệt đối không mở JSON gõ thẳng từng `scene` từ đầu tới cuối trong một lượt. Trước khi viết câu đầu tiên, phải chốt đủ **4 nguyên liệu thực chứng**:

1. **Nguyên liệu 1 — Chi tiết mở màn nhìn/đếm được ngay giây 0 (`Cold-Open Scene`):**
   - *Cấm:* Mở bằng câu khái quát trừu tượng (*"Có một cuộc tranh cãi kéo dài nhiều năm..."*, *"Trong bối cảnh kinh tế biến động..."*, *"Khi ánh đèn sân khấu khép lại..."*).
   - *Bắt buộc:* Mở bằng **1 thời điểm/địa điểm thật + 1 hành động hoặc con số đếm được bằng mắt** ngay trong 2 câu đầu.
   - *Mẫu chuẩn:* *"Trưa 16/11/2026 trên đường băng sân bay Bảo An, tôi ngồi đếm lại từng hàng tiêu binh đón khách: 6 hàng lính danh dự, 20 hàng thiếu nữ cầm hoa..."* hoặc *"Năm 2025, Philippines mua của Việt Nam 3,2 triệu tấn gạo, tức là cứ 10 hạt gạo mình xuất ngoại thì 4 hạt chảy sang chợ Manila."*
2. **Nguyên liệu 2 — Phép quy đổi số liệu sang đơn vị đời sống (`Tangible Ratio`):**
   - Mọi con số hàng triệu/tỷ/phần trăm khô khan phải đi kèm ít nhất 1 vế dịch sang đơn vị cầm nắm được bằng từ nối **`"tức là"`**, **`"tính ra"`**, **`"cứ [X]... thì [Y]"`**, **`"đủ tiền mua..."`**, **`"gấp [N] lần"`**.
3. **Nguyên liệu 3 — Mỏ neo Lịch sử / Ký ức đời thực trớ trêu (`Historical Irony Anchor`):**
   - Tìm 1 cột mốc quá khứ có **năm cụ thể + tên địa danh/nhân vật + chi tiết đời sống** tạo độ tương phản với hiện tại (*"Viện lúa Los Baños năm 1966 — nơi đẻ ra lúa Thần Nông IR8 mà nông dân miền Nam gọi vui là lúa Honda vì trúng 1 vụ mua được chiếc xe máy"*).
4. **Nguyên liệu 4 — Phản biện trước câu cãi của người xem (`Pre-emptive Counter-Argument`):**
   - Dự đoán đúng 1 lý lẽ hợp lý nhất mà người xem sẽ dùng để cãi lại luận điểm chính, nêu thẳng lý lẽ đó lên sóng rồi bẻ lại bằng con số thực tế (chi phí ngầm, khấu hao, giới hạn vật lý).

---

## 2. Cấu Trúc 5 Hồi Cho Video Dài YouTube 16:9 (`2.600 – 3.800` từ | `14 – 18` phút | `>= 18` cảnh)

Áp dụng cho luồng `long/script_draft.json` (tối ưu giữ chân khán giả qua 2–3 điểm chèn Mid-roll Ads mà không bị đuối hơi giữa bài):

- **Hồi 1 — Mở màn Thực địa & Nghịch lý Đếm được (`Cảnh 1–3`, `~300–450` từ):**
  - Vào thẳng cảnh thật/con số thật trong 15 giây đầu -> Đặt nghịch lý ngược trực giác -> Nêu rõ góc nhìn cá nhân (xưng `"tôi"` với kênh `goc_nhin_vu`). Không đọc mục lục (*"Video hôm nay gồm 3 phần"*).
- **Hồi 2 — Giải phẫu Bề nổi & Lầm tưởng Số đông (`Cảnh 4–7`, `~550–750` từ):**
  - Trình bày cách giải thích phổ biến nhất mà đám đông đang tin, kèm các con số bề nổi nhìn rất hợp lý — trước khi chỉ ra vết nứt đầu tiên khiến phép tính đó sụp đổ ngoài đời thực.
- **Hồi 3 — Lật Hồ sơ Lịch sử / So sánh Quốc tế (`Cảnh 8–12`, `~700–950` từ — Điểm giữ chân giữa bài):**
  - Mở rộng chiều sâu bằng 1–2 tiền lệ lịch sử hoặc ca đối chứng quốc tế (Thái Lan, Hàn Quốc, Nhật Bản, Singapore, Mỹ, Trung Quốc...) có năm tháng, tên hãng, con số đối xứng rõ ràng. Chuyển ý bằng móc xích tình tiết (*"Chuyện này từng xảy ra y hệt tại... vào năm..."*), tuyệt đối không đếm *"Thứ nhất / Thứ hai / Thứ ba"*.
- **Hồi 4 — Bóc tách Cơ chế Lõi & Dòng tiền / Vật lý Ngầm (`Cảnh 13–16`, `~650–950` từ):**
  - Đi vào tầng sâu nhất của luận điểm: ai thực sự trả tiền, khoản định phí nào ăn mòn lợi nhuận, hoặc giới hạn kỹ thuật nào không thể vượt qua. Mỗi cảnh phải có `visual_intent` tả đúng vật thể/hành động cụ thể.
- **Hồi 5 — Góc nhìn Chốt hạ & Vòng lặp Mở bài (`Cảnh 17–18+`, `~250–450` từ):**
  - Quay lại hình ảnh/con số ở Cảnh 1 với nhận thức mới dứt khoát, thực tế. Không kết bằng câu hỏi nhị phân đóng hộp (*"mỏ vàng hay gánh nặng?"*); đẩy câu hỏi gợi mở trải nghiệm cá nhân của người xem xuống trường `"pinned_comment"`.

---

## 3. Cấu Trúc Nén 5 Nhịp Cho Short Cut 9:16 (`195 – 320` từ | `65 – 95` giây | `>= 5` cảnh)

Short không phải bản tóm tắt nhạt của bài dài, mà rút lấy **1 nghịch lý sắc nhất** để làm phễu:
1. **Cảnh 1 (`0–5s`, `<= 25` từ):** Cú đấm con số/hình ảnh trực diện ngay câu đầu (không mào đầu).
2. **Cảnh 2 (`5–20s`):** Phép quy đổi tỷ lệ đời thường (`"tức là cứ..."`) làm rõ quy mô nghịch lý.
3. **Cảnh 3 (`20–48s`):** Cú lật nguyên nhân thật / cơ chế ngầm (`"đơn giản là vì..."`, `"cho nên..."`).
4. **Cảnh 4 (`48–72s`):** Bằng chứng đối chứng lịch sử hoặc chi phí đánh đổi thực tế (`"vậy mà..."`).
5. **Cảnh 5 (`72–90s`):** Câu chốt gọn thẳng khép vòng về Cảnh 1 (`pinned_comment` giữ nhiệm vụ kích bình luận).

---

## 4. Cấu Trúc & Khung 2 Nhịp Kết Bài Cho Bài Viết Bình Luận (`editorial_article.md` | `650 – 1.250` từ)

Bài viết bình luận độc lập trên Facebook / Threads / Substack cần nhịp đọc tự nhiên, đủ khoảng thở để phần kết lắng lại thay vì phanh gấp vì cạn quota từ:

- **Phân bổ dung lượng (`>= 5` đoạn thoáng mắt):**
  - **Mở bài thực địa (`~90–140` từ):** Vào thẳng chi tiết nhìn/đếm được và xác lập rõ góc nhìn xưng `"tôi"`.
  - **Thân bài 2–3 tầng lập luận (`~350–750` từ):** Triển khai số liệu thực chứng quy đổi đơn vị đời sống, mỏ neo đối chứng và bắt bài phản biện.
  - **Phần Kết 2 nhịp (`~210–320` từ):** Bắt buộc tách thành 2 đoạn riêng biệt để tránh nhồi giải pháp và hạ nhịp tự nhiên:
    1. **Nhịp 1 — Đoạn tháo nút / Hệ quả thực tế (`~120–180` từ):** Chọn tối đa **1–2 đòn bẩy cốt lõi** để mổ xẻ tới nơi tới chốn cơ chế vận hành; cấm liệt kê dồn 4–5 giải pháp vĩ mô vào 1–2 câu.
    2. **Nhịp 2 — Đoạn lắng & Khép vòng (`~90–140` từ):** Tách riêng 1 đoạn không nhồi thêm thông tin hay chính sách mới; chủ động chậm nhịp câu, kéo lại hình ảnh/mỏ neo ở đầu bài dưới góc nhìn điềm tĩnh của `"tôi"`. Cấm mở đoạn cuối bằng `"Cho nên..."` rồi đóng bằng câu khẩu hiệu.

---

## 5. Bảng Chuyển Hóa Câu Văn: Từ "Mùi AI" Sang "Văn Nói Thực Chứng PSMH"

| Thói quen viết của LLM (Bị chặn) | Cách viết lại chuẩn Thực chứng PSMH (Khuyến khích) |
| :--- | :--- |
| *"Trong bối cảnh hiện nay, bài toán sinh tồn của các quán cà phê nằm ở chi phí mặt bằng."* | *"Cứ đi dọc một con phố lớn ở Sài Gòn sau 6 tháng, bạn đếm thử xem có bao nhiêu quán cà phê vừa tháo biển sang nhượng."* |
| *"Bởi lẽ biên lợi nhuận ngành này rất mỏng, qua đó cho thấy rủi ro thanh khoản lớn."* | *"Đơn giản là vì bán một ly cà phê 45 nghìn đồng, trừ tiền mặt bằng, điện máy lạnh và nhân viên xong thì chủ quán chỉ cầm về tay đúng vài nghìn bạc lẻ."* |
| *"Thay vì chạy theo quy mô hào nhoáng, chìa khóa quyết định nằm ở kỷ luật dòng tiền."* | *"Người mới mở quán hay nhẩm doanh thu trên số ghế lúc đông khách, nhưng lại quên khoản tiền cọc mặt bằng 6 tháng đã rút cạn sạch tiền mặt từ ngày chưa mở cửa."* |
| *"Liệu cơn sốt này sẽ hóa thành mỏ vàng dịch vụ hay gánh nặng chi phí vốn?"* | *"Đến lúc tấm biển khai trương còn chưa kịp phai màu sơn, chiếc máy pha cà phê trăm triệu đã phải lên chợ đồ cũ tìm chủ mới."* |
