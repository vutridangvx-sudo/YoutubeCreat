# Hồ Sơ Khán Giả & Từ Khóa Mồi Thị Trường Nhật Bản (`JA`)

Tài liệu tham chiếu cho skill `japan-niche-hunter`.

---

## 1. Ngân Hàng 40+ Từ Khóa Mồi Theo 5 Trụ Cột Faceless

### Trụ cột 1 — `geo_map_history` (Bản đồ 2D/3D, Địa lý & Địa chính trị)
- `なぜ 地図 歴史 解説`
- `地図でわかる 地政学 解説`
- `国境線 なぜ 歪 解説`
- `埋め立て 都市 歴史 地図`
- `日本 地形 なぜ 解説`
- `領土 歴史 地図 3D 解説`
- `海峡 地政学 なぜ 重要 解説`
- `世界地図 秘密 解説`

### Trụ cột 2 — `econ_paradox` (Nghịch lý Kinh tế, Doanh nghiệp & Lịch sử)
- `なぜ 経済 歴史 解説`
- `なぜ 崩壊 仕組み 解説`
- `大企業 なぜ 没落 解説`
- `バブル崩壊 本当の理由 解説`
- `通貨 歴史 なぜ 強い 解説`
- `経済学 歴史の裏側 解説`
- `帝国 崩壊 経済 理由`
- `税金 歴史 なぜ 解説`

### Trụ cột 3 — `science_mystery` (Khoa học dễ hiểu & Bí ẩn chưa giải đáp)
- `未解決 なぜ 科学 解説`
- `もしも 科学 シミュレーション 解説`
- `宇宙 謎 未解明 解説`
- `深海 未知 生物 解説`
- `100年 未解決 事件 考察`
- `ド文系でもわかる 科学 雑学`
- `人体 なぜ 仕組み 解説`
- `数学 未解決問題 解説`

### Trụ cột 4 — `urban_infra_cutaway` (Kiến trúc, Hạ tầng & Giải phẫu công trình)
- `構造 なぜ 建築 インフラ 解説`
- `地下 構造 東京 解説`
- `ダム 橋 巨大建造物 仕組み 解説`
- `新幹線 なぜ 安全 仕組み`
- `日本 住宅 構造 3D 解説`
- `巨大 工場 仕組み 解説`
- `海底トンネル 構造 解説`
- `都市伝説 インフラ 秘密`

### Trụ cột 5 — `nostalgia_culture` (Hoài niệm Showa & Văn hóa - Dân gian)
- `昭和 なぜ 消えた 解説`
- `日本 民俗 謎 歴史 解説`
- `昭和 レトロ 生活 歴史`
- `昔あった 消えた 職業 昭和`
- `日本の風習 本当の意味 解説`
- `江戸時代 庶民 生活 雑学`
- `戦後 復興 奇跡 解説`
- `消えた 鉄道 廃線 歴史`

---

## 2. Công Thức Tiêu Đề & Thumbnail Chuẩn Khán Giả Nhật

### Công thức Tiêu đề (32–45 ký tự tiếng Nhật)
1. **Nghịch lý nhân-quả:** `なぜ[Chủ thể]は[Hành động ngược đời]のか？【[Thẻ chủ đề]】`
   *(VD: `なぜ現代の大国は、昔のように「植民地」を作らなくなったのか？【歴史を変えた経済学】`)*
2. **Bản đồ trực quan:** `【地図でわかる】[Địa danh/Quốc gia]が[Biến cố/Lợi thế]の本当の理由`
3. **Khai mở bí ẩn:** `[Con số]年未解決の「[Tên bí ẩn]」…実は[Góc nhìn mới]だった`
4. **Dễ hiểu cho người không chuyên:** `ド文系でも楽しめる｜[Khái niệm khó]の正体を15分で解説`

### Luật Thumbnail & Telop (Phụ đề trên màn hình)
- **Thumbnail:** Khác với phương Tây thích ít chữ, thumbnail Nhật thắng bằng **2–3 cụm chữ tương phản mạnh** (vàng `#FFD400` + trắng viền đen + đỏ nhấn từ khóa) đặt cạnh bản đồ/đồ họa cắt lớp, tổng **9–13 ký tự kanji/kana** cỡ cực lớn.
- **Telop trong video:** Đặt phụ đề ở đáy màn hình kèm **nhãn góc trên trái (Kicker box)** cố định tên chương hiện tại để người xem trên TV phòng khách lướt qua vẫn hiểu ngay mạch chuyện.

---

## 3. Ranh Giới Pháp Lý & Văn Hóa Nhật Bản Bắt Buộc Tránh

1. **Bản quyền tuyệt đối:** Không lấy cảnh từ Anime, Manga, TV Asahi/NHK/Fuji, hoặc nhạc J-Pop; luôn dùng asset code (`map_animator.py`, `editorial_graphics.py`) và âm thanh sạch.
2. **Phỉ báng danh dự (名誉毀損):** Với tin tội phạm hoặc sụp đổ doanh nghiệp, chỉ dùng sự kiện lịch sử hoặc thông tin đã kết án công khai; tránh quy chụp cá nhân còn sống.
3. **Chuẩn bản đồ quốc tế / thị trường Nhật Bản:** Sử dụng chuẩn bản đồ quốc tế (`map_standard: "international"`, `target_market: "ja"`, Natural Earth / ISO / UN) và địa danh tiếng Nhật chuẩn xác; với kênh thị trường Nhật tạm thời không ép nhãn riêng Hoàng Sa & Trường Sa (`show_vn_islands: false`).
