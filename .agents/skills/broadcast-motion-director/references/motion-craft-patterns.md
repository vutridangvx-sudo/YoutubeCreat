# Motion Craft Patterns & Continuity Rules (`d:\social-video-pipeline`)

Tài liệu kỹ thuật quy định cách thiết kế chuyển động, nối cảnh và triển khai cụ thể trên `remotion/` và nhánh HTML/Playwright (`editorial_graphics.py`, `doc_templates/renderer.html`, `web_graphics.py`).

---

## 1. Motion Language Spec & Tone Matrix

Trước khi animate bất kỳ shot nào, chốt **1 ô duy nhất** trong ma trận dưới đây cho toàn bộ video (cấm trộn lẫn phong cách giữa các cảnh):

| | **Soft (Hữu cơ, êm)** | **Sharp (Dứt khoát, chính xác)** |
| :--- | :--- | :--- |
| **Calm** | Tạp chí văn hóa, tiểu luận chậm | **Editorial / Broadcast (`goc_nhin_vu`, Kinh tế – Chính luận — MẶC ĐỊNH)** |
| **Kinetic** | Lifestyle, kể chuyện đời thường | Tin nóng dồn dập, phân tích kỹ thuật tốc độ cao |

### Thông số mặc định cho **Calm–Sharp (Editorial/Broadcast)**
- **Base timing unit:** `0.40s` (`12 frames` @ 30fps). Nhịp nhỏ: `0.20s` (`6f`); nhịp lớn: `0.60s` (`18f`).
- **Tối đa 2 đường cong easing cho cả phim:**
  - *Entry / Landing:* `cubic-bezier(0.22, 1, 0.36, 1)` (vào gọn, hãm êm, không nảy lố).
  - *Exit:* `cubic-bezier(0.55, 0, 1, 0.45)` hoặc `power4.in` (rời khung nhanh bằng `~65–75%` thời lượng vào).
- **Overshoot & Travel Budget:** Overshoot `0–2%` (cấm tuyệt đối `bounce` và `elastic` trên nội dung tài chính/thời sự). Quãng dịch chuyển chuẩn `16–28px` (hoặc `100%` bên trong mask `overflow: hidden`).
- **Hold discipline:** Giữ ít nhất `0.30s` (`9f`) tĩnh có chủ đích sau khi beat chính hạ cánh.

---

## 2. Luật Liền Mạch & Hành Động (Continuity & Performance)

### Cấm tuyệt đối Idle Wobble
Không bao giờ dùng `Math.sin(frame)` để làm thẻ/chữ lắc lư, bập bềnh hay phát sáng nhấp nháy lúc đứng yên. Mọi khung hình giữa lúc vào và lúc ra phải kể chuyện bằng **1 trong 3 tuyến chuyển động có nghĩa**:
1. **Staged Reveals:** Chia dữ liệu thành 2–3 nhịp mở ra đúng lúc giọng đọc chạm `spoken_anchor`.
2. **Camera with Intent:** Máy quay đẩy/kéo nhẹ liên tục (`scale 1.0 → 1.06`) có hướng rõ ràng về phía chủ thể.
3. **Sequenced Data Life:** Thanh biểu đồ dâng theo thứ tự, đường line vẽ từ trái sang phải, con số đếm tới giá trị chốt rồi dừng dứt khoát.

### Stillness Before Climax (Khoảng lặng trước đòn quyết định)
Trước khi tung con số hoặc tiêu đề đắt giá nhất của đoạn, chừa `0.30–0.60s` (`9–18f`) **đứng yên hoàn toàn** để mắt người xem khóa tiêu điểm.

### Cut-the-Curve Seams (Cắt cảnh giữ đà vận tốc)
Thay vì để cảnh A dừng hẳn rồi mới chuyển sang cảnh B (gây cảm giác slide PowerPoint rời rạc), cắt khi cả hai phía đều đang chuyển động cùng vector:
- **X / Y Seam:** Cảnh A tăng tốc rời khung theo `power4.in` (`~0.28s`, dịch chuyển `~12%` chiều ngang/dọc khung hình, `opacity` tắt sớm ở `30%` hành trình); cảnh B vào cùng hướng theo `power4.out` (`~0.34s`, khởi đầu ở `opacity: 0.35` giữa đường chạy).
- **Z-Axis Scale-Sign Rule:** Cùng dấu đạo hàm tỷ lệ (`d(scale)/dt`):
  - *Forward Zoom-Through:* Cảnh A phóng to (`1.0 → 1.14`) → Cảnh B phóng tiếp từ nhỏ hơn vào (`0.88 → 1.0`).
  - *Inverse Zoom-Through:* Cảnh A thu nhỏ (`1.0 → 0.90`) → Cảnh B hạ cánh từ lớn hơn (`1.12 → 1.0`).
  - Cấm đảo ngược dấu scale giữa điểm cắt.

### Waterfall Entry (Mở màn phân lớp có nhịp)
Khi xuất hiện cụm Headline + Kicker + Rule line:
- Stagger `3–5 frames` (`0.10–0.16s`) giữa các phần tử (tổng chuỗi stagger `≤ 0.45s`).
- Ưu tiên **masked slide** (`overflow: hidden` trên thẻ bọc + `translateY(105% → 0%)` + `opacity` bật dứt khoát `0 → 1` trong 2–3 frame) thay vì mờ dần chậm chạp.

---

## 3. Mẫu Triển Khai Trên Remotion (`d:\social-video-pipeline\remotion\src\`)

1. **Tập trung Token:** Đặt toàn bộ palette, easing, typography, spring preset trong `remotion/src/theme.ts`. Cấm hardcode mã hex hay `Easing` rải rác trong `compositions/*.tsx`.
2. **Luôn clamp & dùng Easing/Spring:**
   ```ts
   import { Easing, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';

   export const EDITORIAL_EASE = Easing.bezier(0.22, 1, 0.36, 1);
   export const EXIT_EASE = Easing.bezier(0.55, 0, 1, 0.45);

   const frame = useCurrentFrame();
   const { fps, durationInFrames } = useVideoConfig();

   // Entry: 16 frames (~0.53s)
   const enter = interpolate(frame, [0, Math.round(0.53 * fps)], [0, 1], {
     easing: EDITORIAL_EASE,
     extrapolateLeft: 'clamp',
     extrapolateRight: 'clamp',
   });

   // Exit: nhanh hơn entry (~9 frames)
   const exitStart = Math.max(Math.round(0.6 * fps), durationInFrames - Math.round(0.3 * fps));
   const exit = interpolate(frame, [exitStart, durationInFrames], [0, 1], {
     easing: EXIT_EASE,
     extrapolateLeft: 'clamp',
     extrapolateRight: 'clamp',
   });
   ```
3. **Media & Font chuẩn repo:**
   - Gọi `ensureLocalVietnameseFonts()` từ `../fonts` ở đầu mỗi composition để khóa font `BeVietnamPro`.
   - Video nền B-roll bắt buộc dùng `<OffthreadVideo>` (không dùng `<Video>`).
   - Mọi thông số frame tính theo `fps` từ `useVideoConfig()`, không viết số frame cứng.
4. **Lệnh render frame tĩnh kiểm tra trực quan (bắt buộc sau khi sửa):**
   ```powershell
   npx --prefix "d:\social-video-pipeline\remotion" remotion still src/index.ts <CompId> "<out_png>" --frame <N> --overwrite
   ```

---

## 4. Mẫu Triển Khai Trên HTML / Playwright (`editorial_graphics.py`, `doc_templates/renderer.html`, `web_graphics.py`)

- **Virtual-Clock Deterministic Stepping:** Hàm render theo thời gian `t_sec` phải ánh xạ `progress` qua hàm cubic-bezier/quartic (`1 - (1 - p)^4`), không truyền trực tiếp `p` tuyến tính vào `transform` hay `opacity`.
- **Tránh lỗi Compositor của Chromium Headless:** Tuyệt đối **không** đặt `filter: blur(...)` và `opacity` cùng lúc trên một DOM element (sẽ gây nháy hoặc sai alpha). Nếu cần blur transition, đặt `filter: blur(...)` ở wrapper ngoài và `opacity` ở phần tử con bên trong.
- **Tách rạch ròi vai trò engine:**
  - Dùng `remotion/` hoặc `src/editorial_graphics.py` cho card toàn khung hình, typography báo chí, timeline, quote card.
  - Dùng `src/web_graphics.py` (Apache ECharts + Rough.js) cho biểu đồ tương tác động (`bar_chart`, `line_chart`, `sankey_flow`, `donut_breakdown`).
  - Dùng `src/map_animator.py` hoặc `src/doc_renderer.py` cho bản đồ (luôn bật đầy đủ Hoàng Sa & Trường Sa).
  - Giữ `src/tactical_graphics.py` (Pillow RGBA) riêng cho lớp overlay gọn nhẹ đè trực tiếp lên B-roll động.
