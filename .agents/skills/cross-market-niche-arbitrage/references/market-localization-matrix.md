# Ma Trận Bản Địa Hóa Đa Thị Trường (Transcreation & Localization Matrix)

Tài liệu tham chiếu cho skill `cross-market-niche-arbitrage`. Dùng khi chuyển một format thắng từ thị trường nguồn sang thị trường đích mà **không reup thô** và **không dịch word-by-word**.

---

## 1. Bảng Thông Số Vận Hành Theo Thị Trường

| Mã | Thị trường | Tầng RPM tương đối | Tốc độ đọc chuẩn (WPM / ký tự/phút) | Đơn vị tiền & đo lường ưu tiên | Phong cách Hook & Packaging thắng |
|---|---|---|---|---|---|
| `en` | English (US/UK/Global) | **Tier-1 High RPM** | ~150 từ/phút | USD (`$`), tỷ lệ đôi (miles/km, °F/°C) | Hook nghịch lý trực diện 2 câu đầu; Thumbnail tối đa 2–4 từ tương phản cao |
| `de` | Deutsch (DACH) | **Tier-1 High RPM** | ~140 từ/phút | EUR (`€`), hệ mét chuẩn | Phân tích số liệu thực chứng, trích năm/nguồn rõ, tránh giật tít rỗng |
| `ja` | 日本語 (Japan) | **Tier-1.5 Mid-High RPM** | ~320 ký tự/phút | JPY (`円`, `億円`, `万円`), hệ mét | Giọng tài liệu điềm tĩnh (`です/ます`), chữ telop dày đặc trên màn hình, bản đồ/cắt lớp chi tiết |
| `ko` | 한국어 (South Korea) | **Tier-1.5 Mid-High RPM** | ~240 âm tiết/phút | KRW (`원`, `억원`), hệ mét | Nhịp dựng nhanh 2–3.5s/cảnh, card so sánh đối xứng và số liệu nổi bật |
| `fr` | Français (FR/CA) | **Tier-1.5 Mid-High RPM** | ~155 từ/phút | EUR (`€`), hệ mét | Góc nhìn phản biện tri thức, cấu trúc lập luận mạch lạc |
| `pl` | Polski (Poland) | **Tier-1.5/2 Central Europe** | ~145 từ/phút | PLN (`zł`, `mld zł`), EUR (`€`), USD (`$`), hệ mét | Giọng tài liệu báo chí phân tích khách quan, dữ kiện & bản đồ 2D/3D rõ ràng, tránh dịch máy Anh–Ba Lan |
| `vi` | Tiếng Việt (VN) | **Tier-2 Local Cultural Advantage** | ~285 từ/phút | VNĐ (`tỷ đồng`), USD quy đổi, hệ mét (`°C`, `m²`) | Kể chuyện gần gũi, quy đổi số liệu sang vật dụng đời thường VN, câu ngắn 15–20 từ |
| `id` | Bahasa Indonesia (ID) | **Tier-3 High-Volume / Long-Session** | ~145 từ/phút | Rp (`juta/miliar rupiah`), USD (`$`), hệ mét | Kể chuyện tài liệu dài hơi **18–35 phút** kiểu Netflix (*Misteri / Sejarah Nusantara*), tối ưu mid-roll & giữ chân di động |
| `es` | Español (LATAM & Spain) | **Tier-2 Global Volume** | ~160 từ/phút | USD (`$`) / MXN / EUR, hệ mét | Español neutro (tránh tiếng lóng quá hẹp 1 nước), đẩy kịch tính cảm xúc cao ở 30s đầu |
| `pt` | Português (Brazil & PT) | **Tier-2 Global Volume** | ~155 từ/phút | BRL (`R$`) / USD (`$`), hệ mét | Ưu tiên văn phong tự nhiên Brazil (`PT-BR`), nhịp kể nhanh và trực diện |

---

## 2. Bốn Quy Tắc Transcreation Bắt Buộc (Không Dịch Nguyên Văn)

1. **Đổi neo văn hóa (Cultural Anchor Swap):**
   - Khi đưa kịch bản Mỹ/Trung/Nhật sang `VI`: thay toàn bộ tiền tệ (tệ/đô quy đổi hoặc đối chiếu mức sống Việt Nam), địa danh ví dụ, tên nhân vật và nền tảng liên lạc (Zalo, ký túc xá, tuần quân sự, xe máy) — tuyệt đối không để lọt *"Bắc Kinh, vạn tệ, WeChat, thiếu gia"*.
   - Khi đưa từ `VI`/`CN` sang `EN`/`ES`/`JA`: bỏ toàn bộ thành ngữ nội địa khó hiểu, quy đổi ví dụ sang bối cảnh quen thuộc ở nước đích (Wall Street, Tokyo/Shinkansen, hoặc ví dụ phổ quát toàn cầu).
2. **Kiểm tra Multi-Language Audio trước khi chọn thị trường:**
   - Nếu video outlier nguồn đã có sẵn track audio tiếng Tây Ban Nha (`es`) hoặc tiếng Nhật (`ja`) do chính chủ phát hành, **tránh đánh đè trực tiếp cùng chủ đề hẹp đó**; ưu tiên thị trường chưa có bản lồng tiếng chính chủ hoặc đổi hẳn góc khai thác bản địa.
3. **Chống lặp hàng loạt (*Inauthentic Content*):**
   - Mỗi tập xoay vòng 5 trục (Góc Hook × Động lực cốt lõi × Loại bằng chứng × Bối cảnh mở đầu × Dư âm kết).
   - Độ dài tối ưu cho Video Dài YouTube mid-roll: `12–18` phút (tương đương `~3.400–5.000` từ tiếng Việt, `~1.800–2.700` từ tiếng Anh, `~3.800–5.700` ký tự tiếng Nhật).
4. **Ràng buộc an toàn bản đồ (`VI` & Quốc tế):**
   - Mọi sản phẩm tạo tại `D:\social-video-pipeline` có hiển thị bản đồ Việt Nam hoặc Biển Đông bắt buộc thể hiện đủ **Quần đảo Hoàng Sa** và **Quần đảo Trường Sa** (`show_vn_islands: true`), không dùng AI sinh ảnh vẽ bản đồ.

---

## 3. Chiến Lược Đặt `--market-query` Chuẩn Khi Quét

Không dùng 1 cụm từ dịch máy cứng nhắc cho mọi thị trường. Khi chạy `niche_arbitrage_scanner.py audit`:
- **Thị trường `en`:** Ưu tiên cụm từ người xem hay gõ (`3d map history documentary`, `how empires fell`, `what if you survived`).
- **Thị trường `vi`:** Dùng cách gọi tự nhiên của YouTube Việt (`bản đồ lịch sử đế chế`, `giải mã địa lý`, `chuyện kể sinh tồn`).
- **Thị trường `ja`:** Dùng từ ghép Kanji + Katakana + `解説` hoặc `なぜ〜` / `地図でわかる` (`なぜ 地図 歴史 解説`, `地理 3D 解説`, `未解決 なぜ 科学 解説`).
- **Thị trường `id`:** Dùng cụm từ tự nhiên kiểu tài liệu Indonesia (`sejarah nusantara misteri dokumenter`, `misteri belum terpecahkan dokumenter`, `mengapa peta negara sejarah dokumenter`, `bagaimana jika sains dokumenter`).
- **Thị trường `pl`:** Dùng cụm từ 2–4 từ tự nhiên tiếng Ba Lan (`geopolityka na mapie`, `ekonomia na mapie`, `dlaczego kraj jest bogaty geopolityka`, `mapa gospodarka światowa` — tránh nhồi từ khóa `dokument` làm YouTube fallback sang kết quả tiếng Anh).
- **Thị trường `es`:** Dùng `documental`, `mapa 3d`, `historia del mundo`, `qué pasaría si`.

---

## 4. Tâm Lý Người Xem & Gu Thể Loại Theo Thị Trường Lập Kênh (Chống Bẫy Khoảng Trống Ảo)

| Thị trường | Thể loại khán giả chuộng nhất (`HIGH_FIT`) | Động lực tâm lý cốt lõi | Thể loại kém hợp / dễ dính bẫy trống ảo (`LOW_FIT`) |
|---|---|---|---|
| **`ja` (Nhật Bản)** | Kinh tế/Tổ chức sụp đổ, Bản đồ/Địa chính trị, Lịch sử/Bí ẩn, Sức khỏe/Lão hóa, Tâm lý, Xếp hạng so sánh, Thiên nhiên | Tư duy nhân–quả (`なぜ`), tối ưu thời gian (`タイパ`), giọng điềm tĩnh `です・ます`, xem TV phòng khách 15–25p | Kinh dị jump-scare, tiểu sử giật gân kiểu Mỹ thiếu số liệu |
| **`id` (Indonesia)** | Lịch sử Nusantara/Bí ẩn, Truyện ma/Mistis, Sinh tồn/Đại dương, Địa chính trị, True Crime, Chân dung/Thể thao, Văn hóa | Kể chuyện điện ảnh giàu cảm xúc, tò mò bí ẩn/tâm linh, phiên xem mobile dài 18–35p buổi tối | Bài giảng công nghệ/triết lý phương Tây khô khan, đụng chạm SARA |
| **`vi` (Việt Nam)** | Kinh tế–Đời sống, Tài chính cá nhân, Truyện ma/Audio đêm, True Crime, Tâm lý, Sức khỏe, Địa chính trị | Thực dụng gắn túi tiền/nhà cửa/việc làm, phản biện sắc sảo đời thường, nghe thụ động buổi tối | Vũ trụ trừu tượng thuần lý thuyết hoặc bar-race không lời dẫn |
| **`en` (Mỹ/Anh/Global)** | Tài chính cá nhân, Tâm lý/Phát triển bản thân, True Crime, Kinh tế/Doanh nghiệp, Khoa học/Vũ trụ, Công nghệ/AI, Lịch sử | Curiosity gap mạnh 25s đầu, cơ chế làm giàu/tối ưu bản thân, điều tra hệ thống ẩn | Văn hóa/ẩm thực chung chung thiếu nhân vật dẫn |
| **`ko` (Hàn Quốc)** | Kinh tế/Chaebol/BĐS, Tài chính cá nhân, Tâm lý quan hệ, True Crime, Xếp hạng so sánh, Công nghệ/AI, Địa chính trị | Áp lực cạnh tranh, dữ liệu so sánh trực quan, nhịp dựng nhanh 2–3.5s/cảnh trên tàu điện | Truyện ru ngủ / thiên nhiên nhịp quá chậm |
| **`es` (LATAM & TBN)** | Lịch sử/Văn minh cổ, True Crime, Kinh dị/Bí ẩn, Khoa học/What-If, Chân dung/Thể thao, Sinh tồn, Tâm lý | Kịch tính cảm xúc cao 25s đầu, huyền thoại có thật, Español neutro đa quốc gia | Kỹ thuật/B2B khô khan thiếu kịch tính con người |
| **`pl` (Ba Lan)** | Địa chính trị Trung–Đông Âu, Kinh tế số liệu, Lịch sử châu Âu/Thế chiến, Công nghệ/Hạ tầng, Khoa học, True Crime | An ninh NATO/EU, năng lượng, dữ kiện khách quan kèm bản đồ 2D/3D (13–20p) | Truyện ma / xếp hạng giật gân thiếu dữ liệu |
| **`de` (DACH)** | Kinh tế/Công nghiệp, Địa chính trị, Khoa học, Lịch sử, Công nghệ/Kỹ thuật, Tài chính cá nhân | Tư duy thực chứng, nguồn trích minh bạch, phân tích sâu trung lập | Clickbait cảm xúc kiểu Mỹ, truyện kinh dị |
