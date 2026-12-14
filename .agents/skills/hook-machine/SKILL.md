---
name: hook-machine
description: >-
  Xây dựng bộ tiêu chuẩn chấm Hook thực chứng (15–20 luật) và đo trực tiếp tâm lý khán giả thật trên YouTube
  (`research-comments` lấy Autocomplete + 20s mở đầu video thắng + top comment sạch không cần API key; `research-hooks`
  rút 15–20s mở đầu + dải 3 khung hình 0s/2s/4s), sau đó viết 6–8 phương án Hook mới hoặc chấm điểm & nâng cấp Hook
  nháp theo đúng DNA từng kênh (`goc_nhin_vu`, `hokai_keizai_jp`, `map_keizai_jp`, `mapa_ekonomii_pl`, `kosmos_nauka_pl`).
  Dùng khi người dùng hỏi "viết hook cho chủ đề X", "người xem có quan tâm chủ đề này không", "hook này ổn chưa",
  "chấm điểm 30 giây đầu", "làm intro hút hơn", hoặc "xây hook rubric từ kênh đối thủ".
  KHÔNG thay thế toàn bộ khâu kiểm định Packaging CTR (`youtube-packaging-director`) hay phản biện kịch bản 5 trục (`script-review-director`).
---

# Hook Machine — Xưởng Đo Tâm Lý Khán Giả & Viết Hook 0–30s Thực Chứng Đa Kênh

Skill thuộc lớp **Shared Core** của `D:\social-video-pipeline`, chống bệnh **"viết Hook bằng logic lạnh của người đọc báo cáo"** bằng cách bắt buộc nghe ngôn ngữ & nỗi lo thật của khán giả trước khi đặt bút.

---

## 1. Nguyên Tắc Bất Biến (Áp Dụng Mọi Kênh)

1. **Tâm lý đời thực đi trước — Số liệu nghịch lý đi sau (`0–30s`):**
   - **`0–10s` (Click Confirmation + Chạm Định Kiến/Nỗi Lo Thật):** Mở bằng đúng hình ảnh quen thuộc, định kiến số đông hoặc nỗi lo sát da thịt vừa đo được từ comment khán giả (**tối đa 0–1 con số dễ nuốt**, cấm mở bằng giọng đọc sổ sách/báo cáo vĩ mô khô cứng, cấm chào hỏi/tự giới thiệu).
   - **`10–22s` (Stakes / Contrast — Cú Lật Thực Chứng):** Tung cặp số liệu đối nghịch đắt giá nhất của tập để bẻ gãy niềm tin mặc định ở nhịp đầu.
   - **`22–30s` (Open Loop / Payoff Promise):** Đặt câu hỏi mở chạm thẳng túi tiền/tương lai người xem hoặc hé lộ cơ chế ngầm — **không spoil đáp án ngay trong Hook**.
   - *(Định dạng Short `9:16`: nén trọn 3 nhịp vào **`0–8s` / ~20–25 từ**).*
2. **Tách vai Tiêu đề ↔ Thumbnail ↔ Hook:** 3 lớp bổ trợ chéo nhau; tuyệt đối không đọc lặp nguyên văn chữ trên Tiêu đề hay Thumbnail ở 2 câu đầu.
3. **Tôn trọng câu gốc của người dùng:** Khi chấm/sửa hook của người dùng (đặc biệt kênh `goc_nhin_vu`), giữ ý gốc làm mốc chuẩn (baseline) — không âm thầm làm mất giọng xưng `"tôi"`.
4. **Đa kênh & đa ngôn ngữ:** Mỗi kênh lưu rubric riêng tại `runs\research_intel\rubrics\<channel_id>_hook_rubric.md`, bám sát `config/channels/<channel_id>.json` (`vi`, `ja` `です・ます調`, `pl`, `en`, `id`).

---

## 2. Bước 0 Bắt Buộc Khi Viết / Chấm Hook Theo Chủ Đề — Đo Tâm Lý Khán Giả Thật (`research-comments`)

**Cấm đoán mò tâm lý người xem bằng suy diễn bàn giấy.** Trước khi viết hoặc chấm Hook cho một chủ đề, chạy lệnh `research-comments` (0 API key, tự lọc rác quảng cáo/link spam):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-comments `
  --channel goc_nhin_vu `
  --topic "<tu_khoa_chu_de>" `
  --top-videos 4 `
  --max-comments 12
```

*(Có thể truyền thêm nhiều cụm từ khóa hoặc link video đối thủ trực tiếp ở cuối lệnh.)*

Đọc `audience_pulse.md` vừa xuất bằng `read_file` và rút ra 3 dữ kiện thực chứng trước khi viết:
1. **Khán giả tự gõ tìm gì** (YouTube Autocomplete theo đúng thị trường kênh `VN`/`JP`/`PL`/`ID`/`US`).
2. **Nỗi sợ, bức xúc & niềm tin mặc định lớn nhất** trong top comment nhiều like nhất (xem khán giả đang hiểu nhầm điểm gì mà dữ liệu của mình bẻ ngược được).
3. **Cách các video thắng trăm nghìn view mở miệng 20 giây đầu** (họ dùng hình ảnh đời thường gì thay vì đọc báo cáo khô).

---

## 3. Chế Độ A — Xây / Cập Nhật Hook Rubric Từ Kênh Thắng (`research-hooks`)

1. **Thu thập mẫu hook + dải khung hình mở đầu (0 API key, chống HTTP 429):**
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-hooks "@kenh_doi_thu_1" "@kenh_doi_thu_2" `
     --channel goc_nhin_vu `
     --max-videos 40 `
     --top 12 `
     --min-outlier 2.0 `
     --hook-sec 20 `
     --frames
   ```
2. **Đọc dữ liệu thật:** Dùng `read_file` mở `hooks_report.md` và các dải khung hình `hook_frames/<vid>_open3.jpg` (`0s | 2s | 4s`).
3. **Tổng hợp `15–20` luật thực chứng** (kèm ví dụ + link nguồn thật) vào `D:\social-video-pipeline\runs\research_intel\rubrics\<channel_id>_hook_rubric.md`.

---

## 4. Chế Độ B — Viết Hook Mới Hoặc Chấm Điểm Hook Nháp

Sau khi đã chạy **Bước 0 (`research-comments`)** và đọc `config/channels/<channel_id>.json` (+ `rubrics/<channel_id>_hook_rubric.md` nếu có) + Tiêu đề/Thumbnail dự kiến:

- **Khi viết Hook mới:**
  - Tóm tắt ngắn gọn **3 tâm lý thật từ comment khán giả** vừa đo được.
  - Viết **6–8 phương án Hook** theo các góc tâm lý khác nhau (kèm gợi ý **khung hình 0–3s** khớp `production_archetype`), đảm bảo 10 giây đầu chạm cảm xúc/định kiến đời thực rồi mới tung nghịch lý số liệu.
  - Chấm điểm (`1–10`) trên 5 trục (*Chạm tâm lý thật 0–10s*, *Cú lật số liệu 10–22s*, *Open Loop 22–30s*, *Tách vai Tiêu đề/Thumbnail*, *Khẩu ngữ TTS + ngôi xưng kênh*) và chốt **Top 2**.
- **Khi chấm & sửa Hook của người dùng:**
  - Đối chiếu bản nháp với cả Rubric lẫn comment thật của khán giả (chỉ rõ chỗ nào còn "lạnh/báo cáo hóa" hoặc lặp tiêu đề), rồi đưa **3 bản nâng cấp** giữ nguyên luận điểm gốc.
