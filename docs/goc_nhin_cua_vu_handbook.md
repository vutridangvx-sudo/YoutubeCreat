# Sổ Tay Vận Hành Kênh Cá Nhân: Góc Nhìn Của Vũ (`@GocNhinCuaVu`)

## 1. Hồ Sơ Định Danh Kênh

| Hạng mục | Cấu hình đã khóa |
| :--- | :--- |
| **Tên kênh & Watermark** | **Góc Nhìn Của Vũ** (`@GocNhinCuaVu`) |
| **Mã định danh (`--channel`)** | `goc_nhin_vu` |
| **File cấu hình DNA** | [goc_nhin_vu.json](file:///d:/social-video-pipeline/config/channels/goc_nhin_vu.json) |
| **Cơ sở dữ liệu riêng** | `d:\social-video-pipeline\data\goc_nhin_vu.db` |
| **Giọng đọc định danh** | **`Thanh Bình`** (`159 Hz`, Nam Bắc sáng kể chuyện, `VieNeu-TTS 48kHz`, `1.00x`, `-14 LUFS`) |
| **Nền âm thanh độc quyền** | `editorial` (`58Hz + 145Hz` quãng 5 ấm, sạch 100% bản quyền, tự nén sidechain khi có lời đọc) |
| **Ngôi xưng & Văn phong** | Xưng **`"tôi"`** — giữ nguyên luận điểm gốc của Vũ (*"ý của tôi"*), viết theo [quy_chuan_viet_kich_ban_psmh.md](file:///d:/social-video-pipeline/docs/quy_chuan_viet_kich_ban_psmh.md) |
| **Đầu ra mỗi tập** | `editorial_article.md` (`650–1.250` từ) + `long\final_long_16x9.mp4` (`14–18p`, `16:9`) + `short\final_short.mp4` (`65–100s`, `9:16`) + 2 Dự án **CapCut Desktop** |

---

## 2. Cơ Cấu 4 Trục Chủ Đề (`Pillar Quota`)

1. **`kinh_te_kinh_doanh` (`35%`):** Góc nhìn thực tế về kinh tế, dòng tiền, mô hình kinh doanh, thị trường và bài học thương trường.
2. **`cong_nghe_ai` (`25%`):** Bình luận tác động thật của AI, công nghệ và tự động hóa tới công việc, doanh nghiệp và thu nhập.
3. **`xa_hoi_doi_song` (`25%`):** Phản biện điềm tĩnh các nghịch lý đời sống đô thị, tiêu dùng, giáo dục và văn hóa làm việc.
4. **`thoi_cuoc_quoc_te` (`15%`):** Góc nhìn cá nhân về các biến động lớn trên thế giới và hệ quả chuỗi cung ứng sát sườn.

---

## 3. Cách Vũ Giao Đề Bài Hàng Ngày Cho Agent

Bạn chỉ cần nhắn ngắn gọn ý thô theo tự nhiên, không cần viết trau chuốt. Ví dụ:

> *"Lên bài cho kênh Góc nhìn của Vũ: Chủ đề làn sóng quán cà phê mở ồ ạt rồi đóng cửa sau 6 tháng. Ý của tôi là người mới hay chết vì tính nhẩm doanh thu trên số ghế ngày khai trương mà quên mất tiền cọc mặt bằng 6 tháng và chi phí khấu hao máy pha ngốn sạch dòng tiền trước khi khách quen kịp quay lại."*

### Luồng Xử Lý 2 Bước Tự Động Của Agent:
- **Bước 1 (Lên Bài Viết & Kịch Bản — Dừng chờ Vũ duyệt):**
  - Lưu nguyên văn ý gốc vào `runs\goc_nhin_vu\<slug>\vu_brief.json` và đăng ký vào `data\goc_nhin_vu.db`.
  - Tra cứu số liệu thực tế bồi đắp dẫn chứng định lượng.
  - Viết **Bài bình luận độc lập** `editorial_article.md` (đăng thẳng Facebook/Threads/Substack) và **Bản thảo kịch bản video** `script_draft.json` (xưng *"tôi"*).
  - Tự kiểm tra qua cổng `commentary_studio.py audit-draft` (chặn 100% văn mẫu AI, chặn copy-paste giữa bài viết và kịch bản, kiểm tra Nghị định 147/2024).
  - Trình bạn duyệt nội dung chữ trước.
- **Bước 2 (Săn B-Roll & Dựng Video + CapCut — Chạy ngay khi bạn nhắn `"Duyệt"` / `"Dựng đi"`):**
  - Săn tối thiểu 2 nguồn video `>=1080p` sạch bản quyền, soi từng khung hình khớp từng câu nói (*"Nói cái gì — thấy cái đó"*).
  - Dựng `final_short.mp4` (`1080x1920`, giọng `Phạm Tuyên` 48kHz, phụ đề thông minh tô vàng con số/từ khóa, thẻ dữ liệu động Kinetic Overlay, watermark `@GocNhinCuaVu`).
  - Đẩy bản nháp 5 lớp có sẵn phụ đề rời và keyframe vào thẳng **CapCut Desktop** và khóa sổ nguồn vào `goc_nhin_vu.db`.
