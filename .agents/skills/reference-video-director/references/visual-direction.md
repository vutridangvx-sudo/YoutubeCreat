# Visual direction, đồ họa và bản đồ

## Từ lời đọc đến khung hình
Chia narration thật thành mệnh đề và beat; đánh dấu claim chính, từ nhấn, điểm đổi ý. Chọn một visual job cho từng shot: establish, evidence, process, comparison, reveal, consequence, reset. Dùng chuyển cảnh theo đổi ý/hành động, không chỉ theo dấu câu. Nếu footage không giải thích được claim, chọn chart, map, diagram, hoặc typographic emphasis có nguồn. Cảnh chung chỉ minh họa bối cảnh, không được trình bày như bằng chứng cụ thể. Ghi nhãn "minh họa" / イメージ nếu cần tránh hiểu nhầm.

Ví dụ minh họa (không trích từ video mẫu): “Robot đang thay đổi cách nhà máy Nhật vận hành” → thiết lập nhà máy → robot arm lắp ráp trên dây chuyền → sơ đồ một công đoạn trước/sau (nếu có dữ liệu). Không dùng robot humanoid ở triển lãm để minh họa dây chuyền sản xuất. Nếu không xác minh được nhà máy Nhật, ghi footage minh họa chung hoặc dùng đồ họa riêng.

## Thiết kế hệ thống
- Xác định 5 nhóm token: background, surface, primary text, secondary text, accent, warning. Một accent chính; dùng màu ngữ nghĩa nhất quán. Giá trị hex phải là từ profile đã quan sát hoặc thiết kế mới ghi proposed; không tự ghi là màu mẫu. Chọn palette mới khác nhận diện đối thủ.
- Ưu tiên 1–2 họ font có giấy phép thích hợp; kiểm tra đủ ký tự ngôn ngữ. Với tiếng Nhật cân nhắc Noto Sans JP hoặc font hợp lệ đã có trên máy. Dùng cấp bậc title/label/annotation, tránh chữ quá nhỏ. Baseline 1080p: title 60–90px, label 32–44px, body 38–54px, nguồn 24–30px; thay đổi sau khi xem mobile. Margin an toàn 6% khung hình, tương phản đủ, không chỉ dựa vào màu để mã hóa thông tin.
- Motion: foreground/background có mục đích, ưu tiên reveal theo nhịp giải thích, giữ hình đủ thời gian đọc. Baseline animation 200–500ms cho chuyển nhỏ, 0.5–1.2s cho biểu đồ phức tạp; đây là đề xuất không phải số đo mẫu. Không áp transition hàng loạt.
- Bố cục: một thông điệp chính mỗi frame; 3–5 mục max cho so sánh nhanh; tập trung mắt vào data point đang được nhắc. Không dùng hiệu ứng ngẫu nhiên để lấp timeline. Không chép template/logo đồ họa độc quyền.

## Biểu đồ / bản đồ
- Tạo dữ liệu `data/<id>.csv` + provenance: URL nguồn, thời điểm, đơn vị, kỳ báo cáo, phương pháp, license/terms, file snapshot khi được phép. Phân biệt actual/forecast; không bịa số; ghi rõ missing, tránh nội suy nếu không giải thích.
- Chọn bar cho hạng/so sánh, line cho xu hướng, map cho phân bố địa lý, diagram cho cơ chế. Trục bar từ 0 mặc định; nếu ngoại lệ phải chú thích rõ. So sánh cùng mẫu số và cùng kỳ; biểu diễn điều chỉnh lạm phát/FX nếu liên quan. Đặt unit, thời gian, nguồn trong khung hoặc credits dễ truy cập.
- Bản đồ: đúng CRS, đơn vị hành chính, thời điểm đường biên; không dùng bản đồ nền/satellite hoặc tiles có quyền không rõ. Dùng nguồn dữ liệu hợp lệ, ví dụ Natural Earth (kiểm từng bộ dữ liệu) hoặc OSM (ODbL, kiểm điều khoản tile riêng), dữ liệu địa lý cơ quan Nhật (kiểm từng dataset). Đối với thị trường Nhật ưu tiên e-Stat, MLIT, METI, BOJ tùy chủ đề; nguồn chính thức vẫn phải kiểm điều khoản. Nếu dữ liệu không xác minh được, dùng sơ đồ ghi "không theo tỷ lệ" hoặc đổi claim.
- Dựng vector có thể sửa (SVG/HTML/Remotion); chỉ chuyển sang PNG/video layer sau khi kiểm tra số liệu và quyền. Bảo toàn data → source → visual. Mỗi asset tự dựng vẫn khai báo upstream data/fonts/icons trong manifest.
- Đối chiếu audio với số được highlight; đảm bảo đồ họa không trượt khỏi claim khi VO thay đổi.

## Audio và nhịp
Narration là master clock. Dùng audio đã tạo thật, chia đoạn theo timestamp; không tự bóp thời lượng audio để ép vào template. Nhạc nền và SFX phải có quyền thương mại riêng, không lấy nhạc kênh tham chiếu. Khi có tiếng hiện trường, kiểm quyền âm thanh và mix để không lấn lời đọc. Preview cut-only tắt âm gốc footage, chỉ dùng narration. Renderer nâng cao có thể duck nhạc và mix, tránh clipping, kiểm loudness theo mục tiêu platform. Đo thử mức âm lượng và nghe lại đầu/cuối mỗi đoạn.
