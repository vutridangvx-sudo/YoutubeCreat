# Footage Hunter và Rights Gate

## Săn đúng đoạn, không chỉ đúng từ khóa
1. Biến từng shot thành visual query: chủ thể + hành động + bối cảnh + địa điểm/thời kỳ + góc máy nếu cần. Tạo truy vấn tiếng bản địa và tiếng Anh, từ cụ thể đến tổng quát; dùng từ khóa loại trừ. Ví dụ: `自動車工場 ロボットアーム 溶接 ライン`, `automotive factory robotic arm welding assembly line`, loại humanoid/exhibition. Không mặc định footage kết quả ở đúng Nhật nếu metadata không chứng minh.
2. Tìm từ nguồn được cấp phép (asset catalog của user, stock được phép, kho lưu trữ/nguồn chính thức có điều khoản rõ, tự dựng); thực hiện truy vấn hạn chế theo từng job, dùng API hợp lệ nếu có, không scrape hàng loạt hoặc tạo tập dữ liệu ML trái điều khoản. Không truy cập tài khoản/token ngoài phạm vi. Không ghi mật khẩu/API key vào output.
3. Đọc trang asset, kiểm tra uploader và điều khoản; nếu chỉ tìm được URL tổng hợp thì truy ngược chủ sở hữu và nguồn cấp phép. Chỉ lấy bản local sau khi quyền tải hợp lệ. Mở footage thật, xem start/mid/end và vùng chuyển động, kiểm tra cảnh cụ thể bằng timestamp. Candidate gồm URL gốc, creator, source_in/out, preview evidence, duration, resolution, confidence, semantic score, license status, reject_reason. Thumbnail hoặc tiêu đề không đủ. Khi không có vision, đừng tự chấm như đã xem.
4. Chấm từng candidate sau khi xem: subject 25, action 25, context/location/time 20, visual job 15, technical fit 10, continuity 5. Tổng 100. Gate bắt buộc: action đúng, bối cảnh không mạo nhận, chất lượng đủ, quyền PASS, xem thật. Chọn >=80; 2–3 phương án backup cho shot quan trọng nếu có. Điểm cao không thay thế quyền. Nếu asset minh họa chung, đánh dấu rõ, không coi là bằng chứng cho claim cụ thể.
5. Trích đúng in/out của đoạn đã xem; không dùng toàn video nguồn tùy tiện. Ghi `viewed_ranges`, thời lượng và SHA256 local. Tái dùng footage chỉ khi có lý do kể chuyện; mặc định không lặp clip liên tiếp. Nếu thiếu, thu hẹp claim, tự dựng diagram/map/chart hoặc dùng asset tự tạo có ghi nhận; không chèn B-roll sai để lấp thời gian.

## Gate quyền (mọi asset)
- PASS chỉ khi có bằng chứng quyền tải, sửa/ghép, sử dụng thương mại đúng phạm vi phân phối (ví dụ YouTube), lãnh thổ, thời hạn; xử lý riêng quyền người, nhãn hiệu, địa điểm, âm nhạc và tài sản upstream. Tách `rights.status` khỏi relevance. `UNKNOWN`/`FAIL` thì loại, thay thế hoặc xin phép. Không có quy tắc an toàn 5/10 giây.
- Lưu URL asset gốc, URL/text giấy phép, ngày kiểm, tác giả, quyền cụ thể, điều kiện, credit, thời hạn nếu có, evidence_path (bản sao/ghi chú có thể truy xuất hợp lệ), third_party_clearance và SHA256. Bằng chứng không phải chỉ là nhãn `royalty free`. Nếu user cấp quyền riêng, lưu phạm vi văn bản và thông tin xác nhận không nhạy cảm. Với asset self-created, lưu source, dữ liệu, quyền font/icon và tool output terms; không tự coi AI là miễn bản quyền.
- CC0/PD: xác minh tình trạng đúng tác phẩm và pháp vực; quyền nhân thân/nhãn hiệu có thể tồn tại. CC BY: thực hiện ghi công, link license, nêu sửa đổi; CC BY-SA: kiểm nghĩa vụ tương thích khi chuyển thể; NC/ND mặc định loại cho dự án thương mại cần chỉnh sửa, trừ khi có quyền riêng rõ ràng. YouTube license mặc định không phải giấy phép tái sử dụng. Cơ quan nhà nước, mạng xã hội, video tin tức và footage không watermark không tự động free.
- Không dùng thủ thuật tránh nhận diện, không cam kết không có claim hoặc chắc chắn bật kiếm tiền. Quyền sử dụng, Content ID và chính sách reused/inauthentic content là 3 bài kiểm tra khác nhau. Cần lập luận, kịch bản, đồ họa, bằng chứng và cách kể chuyện gốc có giá trị thực; tránh video template hàng loạt khác nhau tối thiểu.
- Không lấy nội dung mẫu làm nguồn footage nếu chưa có giấy phép riêng. Không clone giọng thật không được đồng ý. Không lấy nhạc của kênh mẫu.

## Nguồn khởi điểm — kiểm lại từng asset lúc dùng
- https://www.pexels.com/license/ và https://www.pexels.com/terms-of-service/ — kiểm cả hạn chế bên thứ ba, cách dùng và API; không dùng cho thu thập hàng loạt/ML trái phép.
- https://creativecommons.org/cc-licenses/ — loại license và điều kiện.
- https://commons.wikimedia.org/ — đọc trang file cụ thể và provenance.
- https://www.naturalearthdata.com/about/terms-of-use/ ; https://www.openstreetmap.org/copyright — dữ liệu bản đồ và ghi công; điều khoản tile kiểm riêng.
- https://support.google.com/youtube/answer/1311392 — monetization/reused content; https://support.google.com/youtube/answer/2797370 — Content ID.
- https://www.e-stat.go.jp/ ; https://www.mlit.go.jp/ ; https://www.meti.go.jp/ ; https://www.boj.or.jp/ — dữ liệu Nhật; kiểm điều khoản từng bộ.
