# Bộ Thiết Lập & Nhận Diện Thương Hiệu Kênh: 地図で解く世界経済 (`@ChizuKeizaiJP`)

Tài liệu này cung cấp bộ thông tin đồng bộ 100% giữa **YouTube Studio** và hệ thống sản xuất tự động tại `D:\social-video-pipeline` (`--channel map_keizai_jp`), chuyên biệt cho thị trường **Nhật Bản (`ja`, Tier-1.5 Mid-High RPM)**.

---

## 1. Định Vị Kênh & Phân Tách Ranh Giới Nội Bộ

- **Channel ID hệ thống:** `map_keizai_jp` ([map_keizai_jp.json](file:///d:/social-video-pipeline/config/channels/map_keizai_jp.json) | Skill: [SKILL.md](file:///d:/social-video-pipeline/.agents/skills/kenh-map-keizai-jp/SKILL.md) | DB riêng: [map_keizai_jp.db](file:///d:/social-video-pipeline/data/map_keizai_jp.db))
- **Định vị cốt lõi:** Kênh tài liệu địa kinh tế – bản đồ không lộ mặt (*faceless*), giải mã **khoảng cách giàu–nghèo giữa các quốc gia**, **eo biển – kênh đào – điểm nghẽn chuỗi cung ứng toàn cầu** và **nghịch lý lịch sử kinh tế trên bản đồ 2D/3D** bằng thống kê sơ cấp, văn phong chuẩn mực (`です・ます調`), vào thẳng nghịch lý ngay từ giây 0 theo chuẩn xem TV phòng khách (**タイパ / Taipa**).
- **Tách biệt hoàn toàn khỏi 2 kênh Nhật khác trong hệ thống (`Channel Routing Boundary`):**
  - Không trùng [hokai_keizai_jp.json](file:///d:/social-video-pipeline/config/channels/hokai_keizai_jp.json) (`崩壊の構造｜経済と組織のなぜ` / `@HokaiKozoJP` — chuyên cơ chế sụp đổ nội bộ của một tập đoàn/tổ chức đơn lẻ và tổ chức học `組織論`).
  - Không trùng [conflict_osint_jp.json](file:///d:/social-video-pipeline/config/channels/conflict_osint_jp.json) (`戦術ファイル・兵器解説` / `@SenjutsuFileJP` — chuyên thông số kỹ thuật vũ khí và học thuyết quân sự).
- **Lợi thế cạnh tranh (`Local Moat`):** Đối chiếu thực nghiệm từ nhóm kênh lớn tại Nhật (`大人の学び直しTV`, `ジオトリ`, `ジオぺディア` — xem [youtube_studio_channel_seo.md](file:///d:/social-video-pipeline/runs/map_keizai_jp/_seo/youtube_studio_channel_seo.md)), phần lớn kênh bản địa hiện nay hoặc nghiêng hẳn sang địa lý tự nhiên thuần túy, hoặc dùng slide tĩnh thiếu Chapters chi tiết. `@ChizuKeizaiJP` khai thác khoảng trống **Video-First (`≥ 65%` cảnh quay thực tế 1080p + `≤ 35%` bản đồ động quốc tế & biểu đồ ngắn `3.5–5.5s`)** kết hợp hành lang chuyển ngữ kiến trúc từ `EN / KO / VI → JA` chưa bị lồng tiếng tự động.

---

## 2. Thông Tin Copy-Paste Lên YouTube Studio

> **Lưu ý kiểm duyệt metadata (`AGENTS.md`):** Toàn bộ khối copy-paste dưới đây tuyệt đối **không chứa ký tự ngoặc nhọn** (`<` hoặc `>`), không spam `#hashtag` trong tiêu đề, không dùng thẻ `ゆっくり解説 / ずんだもん`, và không dùng từ mạo danh cơ quan báo chí (*ニュース番組・報道機関・通信社*).

### 2.1. Tên Kênh & Handle

- **Tên kênh chính thức (khuyên dùng):**
  ```text
  地図で解く世界経済
  ```
  *(Dịch nghĩa: Giải mã Kinh tế Thế giới bằng Bản đồ)*
- **2 phương án tên kênh dự phòng:**
  1. `地図とデータで解く世界経済` *(Giải mã Kinh tế Thế giới bằng Bản đồ & Dữ liệu)*
  2. `地政学アトラス｜世界経済のなぜ` *(Atlas Địa chính trị ｜ Tại sao của Kinh tế Thế giới)*
- **Handle chính thức:** `@ChizuKeizaiJP`
- **Handle dự phòng (nếu trùng trên YouTube):** `@WorldEconMapJP` hoặc `@ChizuGeopolJP`

### 2.2. Bio Ngắn (YouTube Shorts / X / Threads — dưới 140 ký tự)

```text
なぜ資源のない小国が豊かになり、一つの海峡が世界経済を動かすのか？地図と一次統計で国家の富と供給網の逆説を解き明かす解説チャンネル。（※独自の考察であり報道・投資助言ではありません）
```
*(Dịch nghĩa: Vì sao quốc gia nhỏ ít tài nguyên lại giàu có và một eo biển duy nhất có thể xoay chuyển kinh tế toàn cầu? Kênh phân tích giải mã nghịch lý giàu-nghèo và chuỗi cung ứng qua bản đồ & thống kê sơ cấp. ※Phân tích độc lập, không phải cơ quan báo chí hay tư vấn đầu tư.)*

### 2.3. Mô Tả Kênh Đầy Đủ (YouTube Studio → Tùy chỉnh → Thông tin cơ bản)

```text
「地図で解く世界経済」へようこそ。
なぜ資源の少ない小国が豊かになり、資源大国が停滞するのか。
なぜ幅わずか数十キロの海峡や運河ひとつが、世界の物価とサプライチェーンを左右するのか。

このチャンネルでは、世界銀行・IMF・国連・各国政府統計などの一次資料と地図データをもとに、国家の富の格差、海上交通の要衝（チョークポイント）、そして歴史を動かした経済の逆説を1本のドキュメンタリーとしてわかりやすく紐解きます。

■ 扱う主な3つのテーマ
1｜地理と国家の富の逆説
なぜ小国が富裕化し、大国が伸び悩むのか。地形・人口・港湾・制度の違いを地図と統計で比較します。

2｜世界の海峡・運河とサプライチェーン地政学
マラッカ海峡、ホルムズ海峡、パナマ運河、スエズ運河など、世界の物流・エネルギー網を握る要衝の構造を検証します。

3｜世界を変えた経済史と産業の転換点
貿易網の移動、資源の発見、産業構造の変化が国家の興亡をどう塗り替えたのかを因果関係で整理します。

■ コンテンツ制作ポリシーと免責事項
・本チャンネルの動画は、公的統計・公開資料・歴史的経緯に基づく独自のリサーチ解説・考察コンテンツです。報道機関や公的機関の公式見解を代表するものではありません。
・特定の国・地域・企業・個人に対する誹謗中傷や政治的扇動を目的としたものではなく、地理的・経済的構造の理解を深める教養目的で制作しています。
・取り上げる経済指標・産業・市場データは情報提供および教養目的であり、特定の金融商品や投資行動を推奨・助言するものではありません。
```

**Bản dịch tiếng Việt đầy đủ (để đối chiếu):**
> Chào mừng bạn đến với **地図で解く世界経済** *(Giải mã Kinh tế Thế giới bằng Bản đồ)*.
> Vì sao những quốc gia nhỏ ít tài nguyên lại trở nên thịnh vượng, trong khi nhiều cường quốc tài nguyên lại trì trệ? Vì sao chỉ một eo biển hay kênh đào rộng vài chục km lại định đoạt vật giá và chuỗi cung ứng toàn cầu?
>
> Trên cơ sở dữ liệu bản đồ và nguồn thống kê sơ cấp từ Ngân hàng Thế giới (WB), IMF, Liên Hợp Quốc cùng cơ quan thống kê các nước, kênh giải mã một cách dễ hiểu khoảng cách giàu-nghèo giữa các quốc gia, các yết hầu hàng hải (chokepoints), và những nghịch lý kinh tế từng xoay chuyển lịch sử dưới định dạng phim tài liệu phân tích.
>
> **3 chuyên đề chính:**
> 1. Địa lý và nghịch lý giàu-nghèo của các quốc gia: So sánh địa hình, dân số, cảng biển và thể chế qua bản đồ & số liệu.
> 2. Eo biển, kênh đào thế giới & địa chính trị chuỗi cung ứng: Kiểm chứng cấu trúc các điểm nghẽn nắm giữ mạng lưới logistics và năng lượng toàn cầu (Malacca, Hormuz, Panama, Suez...).
> 3. Lịch sử kinh tế và bước ngoặt công nghiệp làm thay đổi thế giới: Hệ thống hóa chuỗi nhân-quả khi tuyến thương mại dịch chuyển và cấu trúc công nghiệp tái định hình sự hưng vong của các quốc gia.
>
> **Chính sách nội dung & Miễn trừ trách nhiệm:**
> - Video trên kênh là nội dung nghiên cứu, giải thích và bình luận độc lập dựa trên thống kê công khai và tiến trình lịch sử; không đại diện cho cơ quan báo chí hay tổ chức công quyền.
> - Không nhằm mục đích phỉ báng hay kích động chính trị đối với bất kỳ quốc gia, vùng lãnh thổ, doanh nghiệp hay cá nhân nào; được sản xuất thuần túy vì mục đích tri thức địa lý – kinh tế.
> - Mọi chỉ số kinh tế, ngành nghề và dữ liệu thị trường chỉ phục vụ mục đích thông tin – giáo dục, không phải khuyến nghị hay tư vấn đầu tư tài chính.

### 2.4. Từ Khóa Kênh (`YouTube Studio → Cài đặt → Kênh → Thông tin cơ bản → Từ khóa`)

Chuỗi `16` từ khóa (`106` ký tự, nằm gọn dưới trần `450/500` ký tự của YouTube Studio, đối chuẩn từ [youtube_studio_channel_seo.md](file:///d:/social-video-pipeline/runs/map_keizai_jp/_seo/youtube_studio_channel_seo.md)):

```text
地図で解く世界経済,地図でわかる,地政学,世界経済,国際経済,国際情勢,経済史,歴史の逆説,経済地理,サプライチェーン,チョークポイント,海峡と運河,豊かな国,教養チャンネル,データ解説,ドキュメンタリー
```

### 2.5. Danh Sách Phát (3 Playlists Khớp Đúng Tỷ Trọng `40% / 30% / 30%`)

1. **`地図で解く「豊かな国・貧しい国」のなぜ` (`geo_map_wealth` — 40%)**
   - Mô tả: `なぜ資源のない小国が豊かになり、資源大国が苦しむのか。地理的条件と経済統計から国家の富の格差を解き明かします。`
2. **`世界の海峡・運河とサプライチェーン地政学` (`chokepoints_supply_chain` — 30%)**
   - Mô tả: `マラッカ・ホルムズ・パナマ・スエズなど、世界経済の生命線を握る海上チョークポイントと物流網の構造を地図で検証します。`
3. **`世界を変えた経済史と産業の転換点` (`economic_paradox_history` — 30%)**
   - Mô tả: `交易ルートの移動や産業構造の転換が、いかにして大国の興亡を塗り替えたのかを歴史データから紐解きます。`

---

## 3. Nhận Diện Thị Giác, Bảng Màu & Tài Sản Đồ Họa

### 3.1. Bảng Màu Editorial Cartography (Đồng Bộ `src/thumbnail_builder.py`)

Tuân thủ nghiêm ngặt `broadcast-motion-director` (tỷ lệ `75% trung tính / 20% vàng đồng bản đồ / ≤ 5% đỏ đất điểm nghẽn`, loại bỏ hoàn toàn lưới cyber neon):

| Vai trò | Tên màu | Mã HEX | RGB | Ứng dụng |
|---|---|---|---|---|
| **Nền chính** | Deep Maritime Ink | `#10151E` | `(16, 21, 30)` | Nền Avatar, Banner, nền tối bản đồ hải trình |
| **Nền thẻ phụ** | Atlas Slate | `#182130` | `(24, 33, 48)` | Thẻ số liệu đối chiếu quốc gia, hộp chú giải bản đồ |
| **Chữ chính** | Editorial Cream | `#F8F5F0` | `(248, 245, 240)` | Tên kênh, tiêu đề chính Thumbnail, telop `Yu Gothic` |
| **Nhấn #1 (20%)** | Brass Compass Gold | `#EAB308` | `(234, 179, 8)` | Mũi tên tuyến thương mại, con số GDP/tỷ trọng nổi bật |
| **Nhấn #2 (≤ 5%)** | Chokepoint Terracotta | `#C84B31` | `(200, 75, 49)` | Tâm điểm nghẽn eo biển (chokepoint node), cảnh báo đứt gãy |

### 3.2. Bộ Tài Sản Hình Ảnh Kênh (`assets/map_keizai_jp/`)

- **Avatar (`1024x1024 px`, `283 KB`):** [logo_avatar_1x1.png](file:///d:/social-video-pipeline/assets/map_keizai_jp/logo_avatar_1x1.png) — Biểu tượng vòng kinh tuyến – vĩ tuyến (`#F8F5F0`) kết hợp mũi tên tuyến hàng hải vàng đồng (`#EAB308`) cắt ngang qua nút thắt eo biển đỏ đất (`#C84B31`) trên nền `#10151E`. Không nhét chữ nhỏ vào trong avatar, đảm bảo hiển thị sắc nét ngay cả khi YouTube thu tròn còn `40x40 px` trên điện thoại (tách biệt hoàn toàn với biểu tượng 3 cột gãy của `@HokaiKozoJP`).
- **Banner (`2560x1440 px`, `1.49 MB`):** [banner_youtube_16x9.png](file:///d:/social-video-pipeline/assets/map_keizai_jp/banner_youtube_16x9.png) — Nền `#10151E` điểm đường cong kinh-vĩ tuyến mảnh kiểu tập bản đồ in ấn ở rìa TV; toàn bộ cụm biểu tượng + tên kênh **`地図で解く世界経済`** + thanh phân cách 2 sắc (`#EAB308` / `#C84B31`) + 3 trụ cột **`地政学 ・ 海上チョークポイント ・ 国家の富の逆説`** + **`@ChizuKeizaiJP`** nằm trọn trong khung an toàn đa thiết bị **`1546x423 px`** chính giữa.

### 3.3. Công Thức Packaging Tiêu Đề & Thumbnail Nhật Bản (`1280x720`)

- **Tiêu đề (`22–38` ký tự CJK, tối đa `45`):** Đưa `【地図でわかる】` hoặc `【地政学】` + câu hỏi nghịch lý `なぜ〜なのか？` ngay vào **20 ký tự đầu** để không bị cắt trên mobile.
- **Thumbnail (`playwright` engine, bỏ trống `subline: ""` trên `16:9`):**
  - `kicker` (`2–4` ký tự/cụm ngắn): Nhãn địa lý/bối cảnh (VD: `資源ゼロの小国`, `幅33kmの要衝`).
  - `highlight_metric`: Con số đắt giá tô vàng `#EAB308` (VD: `GDP世界トップ級`, `原油輸送の2割`, `44km運河計画`).
  - `headline` (`5–8` ký tự Nhật): Kết cục/câu hỏi bổ trợ tiêu đề, không lặp nguyên văn tiêu đề (VD: `なぜ大逆転した？`, `封鎖で何が起きる？`).

---

## 4. Quy Chuẩn Sản Xuất, Bản Đồ Quốc Tế & Pháp Lý Nhật Bản

- **Chuẩn Bản Đồ Quốc Tế (`target_market: "ja"`):** Mọi bản đồ dựng bằng `src/map_animator.py`, `src/doc_renderer.py` hoặc `hyperframes_renderer.py` cho `map_keizai_jp` sử dụng `map_standard: "international"`, `show_vn_islands: false` đúng cấu hình [map_keizai_jp.json](file:///d:/social-video-pipeline/config/channels/map_keizai_jp.json). Tuyệt đối không dùng AI sinh ảnh tự vẽ bản đồ sai biên giới.
- **Tỷ lệ Video-First & Nhịp cắt:** `≥ 65%` B-roll quay thật `≥ 1080p` sạch bản quyền (`--cc-only --strict-license`, ghi `source_credits` khi dùng CC-BY), `≤ 35%` bản đồ & biểu đồ ngắn `3.5–5.5s/shot`, ảnh tĩnh `≤ 12%` (tối đa `2` shot liên tiếp). Áp dụng **Historical Era Gate** cho các giai đoạn trước năm 2005 (`戦後`, `昭和`, `1965年`).
- **Giọng đọc, Phụ đề Telop & Cổng duyệt song ngữ:**
  - Giọng đọc cấu hình: `edge` / `ja-JP-KeitaNeural` (`rate: "+4%"`, `-14.0 LUFS`), bật phụ đề telop tiếng Nhật (`burn_subtitles_long: true`, `burn_subtitles_short: true`, font `Yu Gothic`) kèm `subtitles.srt` rời.
  - Bắt buộc xuất `bilingual_review.md` + vượt qua Subagent `script-review-director` (`script_review_report.md` đạt `Status: PASSED`) và Subagent soi `blind_verify_sheet_*.jpg` + 3 lớp QA `ja_qa_report.md`.
- **Ranh giới Bản quyền & Pháp lý Nhật Bản:** Nhật Bản không có ngoại lệ *Fair Use* rộng như Mỹ — cấm tuyệt đối cắt ghép Anime, Manga, chương trình truyền hình Nhật (NHK, TV Asahi,TBS...), nhạc J-Pop, đọc chép Wikipedia, hoặc suy diễn gây tổn hại danh dự (`名誉毀損`).

---

## 5. 5 Ý Tưởng Tập Mở Màn (Từ Dữ Liệu Radar & Bản Nháp Sẵn Có)

1. **[Tập 1 — `geo_map_wealth` | `PRIME_GAP 76.6`]** *Cùng trúng mỏ dầu khổng lồ: Tại sao Na Uy thành quốc gia giàu bậc nhất còn Venezuela sụp đổ?* (Từ [audit_norway_ja.md](file:///d:/social-video-pipeline/runs/map_keizai_jp/_radar/audit_norway_ja.md) — giải mã địa lý Bắc Hải, quỹ đầu tư quốc gia và "lời nguyền tài nguyên" `資源の呪い`).
2. **[Tập 2 — `chokepoints_supply_chain` | `Outlier 6.15x`]** *Nếu Thái Lan đào kênh Kra dài 44 km, vị thế cảng trung chuyển của Singapore có sụp đổ?* (Từ [discover_20261205.md](file:///d:/social-video-pipeline/runs/map_keizai_jp/_radar/discover_20261205.md) — đối chiếu địa hình eo đất Kra, eo biển Malacca và bài toán chi phí hàng hải đến Nhật Bản).
3. **[Tập 3 — `chokepoints_supply_chain` | `VIABLE_NICHE 66.7`]** *Eo biển Hormuz & Kênh đào Panama: Chuyện gì xảy ra với hóa đơn điện – xăng tại Nhật nếu 2 yết hầu này nghẽn cùng lúc?* (Từ [audit_chokepoint_ja.md](file:///d:/social-video-pipeline/runs/map_keizai_jp/_radar/audit_chokepoint_ja.md) — bản đồ luồng tàu LNG/dầu thô về vịnh Tokyo).
4. **[Tập 4 — `geo_map_wealth` | Đã có nháp `ep00_sample_singapore_gdp`]** *Không tài nguyên, thiếu cả nước ngọt: Địa lý đã biến đảo quốc Singapore thành trạm thu phí của châu Á như thế nào?* (Có thể nâng cấp từ bản nháp [ep00_sample_singapore_gdp](file:///d:/social-video-pipeline/runs/map_keizai_jp/ep00_sample_singapore_gdp) thành tập xuất bản chính thức).
5. **[Tập 5 — `economic_paradox_history` | Đã có nháp `ep01_europe_decline_vs_us`]** *Từng ngang ngửa Mỹ năm 2008: Bản đồ năng lượng và nhân khẩu học lý giải vì sao kinh tế châu Âu tụt lại sau 15 năm?* (Đã có sẵn trọn bộ tại [ep01_europe_decline_vs_us](file:///d:/social-video-pipeline/runs/map_keizai_jp/ep01_europe_decline_vs_us) đạt `Safety 96/100`).
