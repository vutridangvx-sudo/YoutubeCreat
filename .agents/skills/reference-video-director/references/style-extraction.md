# Bóc tách Style DNA dựa trên bằng chứng

## Video tham chiếu khởi tạo
- URL: https://www.youtube.com/watch?v=Q0Q_LA0QQOE
- Trạng thái tại lúc tạo skill: REFERENCE_BLOCKED. Công cụ web không mở được nội dung; chưa xem video, không có timeline hay bảng màu đo thực. Không tự nhận diện tên kênh, màu, font, hiệu ứng, nhịp cắt. Khi chạy Antigravity, cố gắng mở qua trình phát hợp lệ; nếu không quan sát được, dùng tệp người dùng có quyền phân tích hoặc báo chặn.
- Nghiên cứu phong cách không cấp quyền sử dụng lại footage, audio, screenshot, kịch bản hoặc thiết kế gốc.

## Lấy mẫu và kiểm chứng
1. Ghi URL, ngày, metadata thực, thời lượng, khả năng truy cập, loại dữ liệu (video/ảnh/transcript). Tách metadata khỏi visual evidence.
2. Với file hợp lệ dùng scene detection ffmpeg, ảnh start/mid/end, kiểm tra shot ngắn, dissolve, motion trong cùng cảnh. Auto detection chỉ là gợi ý; bổ sung cut bị bỏ qua, bỏ false positive khi đổi ánh sáng. Đọc timestamp thực. Nếu dùng player, ghi timestamp bằng tay; nếu không xem được không đoán.
3. Ưu tiên toàn bộ video; nếu dài, ít nhất hook 0–30s, giữa, kết, và 5 vùng phân tầng; ghi phần trăm thời lượng quan sát, số cảnh, vùng chưa xem. Profile của một video không tự đại diện toàn kênh: muốn kết luận channel-level, phân tích ít nhất 3 video khác chủ đề/đăng khác ngày và ghi ngoại lệ. Nếu không đủ chỉ ghi video-level.
4. Lập shot log: start/end, transcript tóm lược, visual type, subject/action/location, shot scale, camera/motion, overlay, transition, màu/font quan sát, lý do cảnh xuất hiện, nguồn bằng chứng. Dùng `unknown` thay vì bịa. Không chép nguyên kịch bản tham chiếu; chỉ lưu chức năng/cấu trúc và mô tả ngắn.
5. Đo median/IQR shot length, P10/P90 nếu đủ mẫu, tỷ lệ thời lượng B-roll/graphics/maps/chart/other, nhịp hook vs thân, cut vs transition, thời lượng text/label, mức đồng bộ nhấn âm thanh. Chỉ báo số liệu trên tập quan sát. Không coi scene threshold là số liệu cuối.
6. Trích bảng màu từ ảnh có thể quan sát, dùng màu trung vị/đại diện của từng loại màn hình; phân biệt màu footage với màu thương hiệu. Font đoán ghi `hypothesis`, xác minh qua metadata/đối chiếu hoặc chọn font thay thế hợp pháp. Tách logo/nhận diện riêng khỏi nguyên tắc phổ quát.
7. Mỗi rule phải có `evidence` chứa time span, mô tả thấy thực và confidence; `observed` khác `proposed`. Ví dụ rule: chuyển sang sơ đồ khi narration diễn giải quan hệ nhân quả; không chép layout, đối tượng và animation cụ thể của đối thủ.

## Đầu ra
- `reference-log.json`, `style-profile.json`, bảng thống kê theo phần, `storyboard-patterns.md` và 3–5 ví dụ áp dụng cho nội dung khác.
- Profile VERIFIED chỉ khi agent kiểm tra trực tiếp nội dung video, nêu độ phủ và rule có bằng chứng. Nếu chỉ có transcript, chỉ xác minh cấu trúc kể chuyện; phần visual vẫn blocked. Nếu không đủ dữ liệu cho trường nào, giữ unknown.
- Lưu profile mới riêng, đừng ghi đè bản đã dùng cho job trước; không chuyển dữ liệu chưa xác minh thành rule cứng.
