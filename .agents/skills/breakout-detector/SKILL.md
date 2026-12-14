---
name: breakout-detector
description: >-
  Truy vết chính xác video bước ngoặt (breakout video >= 3x trung vị trượt 5–10 video liền trước) làm bật một kênh
  YouTube, phân biệt bứt phá bền vững (nâng hẳn mặt bằng view mới) với ăn may 1 tập, đồng thời gom nhanh lưới
  Thumbnail đối thủ và chuỗi Reels/TikTok/Shorts để mổ xẻ sự thay đổi về chủ đề, packaging và hook bằng
  `research_intel.py` (0 API key). Dùng khi người dùng hỏi "kênh này bật lên từ video nào", "tại sao kênh X đột ngột
  bùng nổ", "soi bước ngoặt kênh đối thủ", "kéo thumbnail kênh X", hoặc "mổ xẻ loạt Reels/TikTok này".
  KHÔNG dùng để reup clip gốc hay thay thế bộ trích xuất 2 skill (`channel-to-skill-extractor`).
---

# Breakout Detector & Short-Form Research Lab (Zero-API-Key)

Skill thuộc lớp **Shared Core** của `D:\social-video-pipeline`, chuyên giải phẫu **điểm bùng nổ tăng trưởng** của kênh đối thủ và **loạt video ngắn tham chiếu** (Reels / TikTok / Shorts) hoàn toàn không cần `YOUTUBE_API_KEY`.

---

## 1. Truy Vết Video Bước Ngoặt Của Một Kênh YouTube

Chạy lệnh `research-breakout` (mặc định quét 80 video gần nhất, tính rolling median 7 video liền trước, ngưỡng breakout `>= 3.0x` và đo `post_baseline_lift` của 5 video sau đó):

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-breakout "@handle_hoac_url_kenh" `
  --max-videos 80 `
  --window 7 `
  --min-ratio 3.0 `
  --format all `
  --extract-hooks
```

*(Dùng `--format long` cho video dài `> 3 phút`, `--format shorts` cho Shorts, hoặc `--lang ja|pl|vi|en` nếu muốn ưu tiên track phụ đề ngôn ngữ cụ thể.)*

### Quy trình phân tích thực chứng (Bắt buộc đọc file đầu ra, không đoán mò)
1. **Đọc báo cáo & biểu đồ:** Dùng `read_file` mở `breakout_report.md` và `breakout_chart.png` trong `runs\research_intel\breakout_<slug>_<YYYY-MM-DD>\`.
2. **Phân loại bước ngoặt:**
   - **Sustained Breakout (`post_baseline_lift >= 1.5x`):** Kênh đổi sang mặt bằng view mới bền vững — ưu tiên mổ xẻ sâu nhất.
   - **One-off Spike (`post_baseline_lift < 1.5x`):** Ăn may theo thời điểm / chủ đề đơn lẻ — ghi chú rõ để tránh học nhầm công thức.
   - Luôn nhắc rõ lưu ý kỹ thuật: số view là **tổng lũy kế hiện tại** (video cũ có nhiều thời gian tích lũy view hơn video mới).
3. **Soi Packaging Before vs Breakout vs After:** Kéo lưới Thumbnail của đúng nhóm video trước/trong/sau bước ngoặt rồi dùng `read_file` soi trực tiếp `thumbs_grid.jpg`:
   ```powershell
   & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-thumbs <url_truoc_1> <url_breakout> <url_sau_1>
   ```
4. **Rút bài học bản địa hóa cho kênh mục tiêu:** Đối chiếu với `config/channels/<channel_id>.json` (`goc_nhin_vu`, `hokai_keizai_jp`, `map_keizai_jp`, `mapa_ekonomii_pl`, `kosmos_nauka_pl`...) và đề xuất **3 mẫu cấu trúc/góc tiếp cận gốc** (tuyệt đối không sao chép lời thoại hay cắt ghép footage của kênh tham chiếu).
5. **Chuyển tiếp nếu cần đào sâu:**
   - Muốn biến hook của các video thắng thành bộ rubric chấm điểm → kích hoạt skill **`hook-machine`**.
   - Muốn trích xuất trọn bộ 2 skill `kichban-*` + `tieu-de-thumb-*` → kích hoạt **`channel-to-skill-extractor`**.

---

## 2. Kéo Lưới Thumbnail Đối Thủ (Packaging Visual Audit)

Khi cần nhìn nhanh 15–30 thumbnail của một kênh/playlist để đối chiếu bố cục chữ & màu sắc với `youtube-packaging-director`:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-thumbs "https://www.youtube.com/@handle/videos" --max 24
```

Dùng `read_file` mở `thumbs_grid.jpg` và đối chiếu với `index.csv` (lưu tại `runs\research_intel\thumbs_<YYYY-MM-DD>\`).

---

## 3. Mổ Xẻ Hàng Loạt Reels / TikTok / YouTube Shorts

Khi người dùng gửi nhiều link Instagram Reels, TikTok hoặc Shorts để học nhịp hook và cấu trúc ngắn:

```powershell
& "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" research-reels "<url_1>" "<url_2>" "<url_3>"
```

Công cụ tự tải về `runs\research_intel\reels_<YYYY-MM-DD>\<id>\` gồm `video.mp4`, `audio.mp3`, `frames/` (1 fps), `contact.jpg` (lưới 6×5), `meta.json` và bảng tổng hợp `ideas.csv` (tự bỏ qua link trùng hoặc link hỏng và báo rõ).
- Dùng `read_file` xem `contact.jpg` + `meta.json` của từng clip để ghi nhận: **Hook 0–3s (hình + chữ trên màn hình)**, **Nhịp cắt (cuts/10s)**, **Cấu trúc Setup → Payoff**, và **3 hướng bản địa hóa sạch** cho kênh Short/Reels của mình.

---

## 4. Ràng Buộc An Toàn (Bắt Buộc)
- Mọi dữ liệu nghiên cứu nằm cô lập trong `runs\research_intel\` — **tuyệt đối không** trỏ vào `runs\<channel>\<slug>\sources\` làm B-roll (luật `project_isolation.py`).
- Chỉ học **cấu trúc, góc nhìn, nhịp dựng**; tuyệt đối không sao chép nguyên văn câu chữ, ảnh bìa hay clip của kênh gốc.
- Khi cần hỏi người dùng làm rõ kênh mục tiêu hoặc phạm vi quét, dùng công cụ `ask_question` của Antigravity (mỗi lần hỏi gọn, đưa gợi ý mặc định lên đầu).
