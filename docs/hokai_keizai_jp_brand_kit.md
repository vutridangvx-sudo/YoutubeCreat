# Bộ Thiết Lập & Nhận Diện Thương Hiệu Kênh: 崩壊の構造｜経済と組織のなぜ (`@HokaiKozoJP`)

Tài liệu này cung cấp bộ thông tin đồng bộ 100% giữa **YouTube Studio** và hệ thống sản xuất tự động tại `D:\social-video-pipeline` (`--channel hokai_keizai_jp`), chuyên biệt cho thị trường **Nhật Bản (`ja`, Tier-1.5 Mid-High RPM)**.

---

## 1. Định Vị Kênh & Phân Tách Ranh Giới Nội Bộ

- **Channel ID hệ thống:** `hokai_keizai_jp` (`config/channels/hokai_keizai_jp.json` | DB riêng: `data/hokai_keizai_jp.db`)
- **Định vị cốt lõi:** Kênh tài liệu giải mã **cơ chế sụp đổ tổ chức/doanh nghiệp lịch sử**, **nghịch lý kinh tế lịch sử** và **điểm gãy chu kỳ công nghiệp** — kể bằng dữ liệu, chuỗi nhân-quả rõ ràng, văn phong lịch sự (`です・ます調`), vào thẳng nghịch lý ngay từ giây 0 theo chuẩn xem TV phòng khách (**タイパ / Taipa**, `16–24 phút`).
- **Tách biệt hoàn toàn khỏi 2 kênh Nhật đang có:**
  - Không trùng [map_keizai_jp.json](file:///d:/social-video-pipeline/config/channels/map_keizai_jp.json) (`地図で解く世界経済` — chuyên bản đồ địa kinh tế, eo biển thương mại, xếp hạng giàu-nghèo quốc gia).
  - Không trùng [conflict_osint_jp.json](file:///d:/social-video-pipeline/config/channels/conflict_osint_jp.json) (`戦術ファイル・兵器解説` — chuyên kỹ thuật vũ khí và học thuyết quân sự).
- **Lợi thế cạnh tranh (`Local Moat`):** Khai thác hành lang **Hàn Quốc → Nhật Bản (`KO → JA`)** và ngách **tổ chức học (`組織論`)** — nơi talkshow lớn (`PIVOT`, `NewsPicks`) chỉ phủ tin thời sự doanh nhân, còn khoảng trống **tài liệu lịch sử kinh tế – cơ chế sụp đổ hệ thống dạng faceless** vẫn còn rất thoáng và chưa bị kênh Mỹ/Hàn auto-dub sang `ja`.

---

## 2. Thông Tin Copy-Paste Lên YouTube Studio

> **Lưu ý kiểm duyệt metadata (`AGENTS.md`):** Toàn bộ khối copy-paste dưới đây tuyệt đối **không chứa ký tự ngoặc nhọn** (`<` hoặc `>`), không spam `#hashtag` trong tiêu đề, không dùng từ mạo danh cơ quan báo chí (*ニュース番組・報道機関・通信社*).

### 2.1. Tên Kênh & Handle

- **Tên kênh chính thức (khuyên dùng):**
  ```text
  崩壊の構造｜経済と組織のなぜ
  ```
  *(Dịch nghĩa: Cấu trúc Sụp đổ ｜ Tại sao của Kinh tế & Tổ chức)*
- **2 phương án tên kênh dự phòng:**
  1. `経済と組織の力学ラボ` *(Phòng nghiên cứu Động lực Kinh tế & Tổ chức)*
  2. `没落の経済学｜歴史と組織の教訓` *(Kinh tế học Suy tàn ｜ Bài học Lịch sử & Tổ chức)*
- **Handle chính thức:** `@HokaiKozoJP`
- **Handle dự phòng (nếu trùng trên YouTube):** `@KeizaiHokaiJP` hoặc `@SoshikiNazeJP`

### 2.2. Bio Ngắn (YouTube Shorts / X / Threads — dưới 140 ký tự)

```text
帝国も企業も、崩れる瞬間には必ず「構造の理由」がある。歴史の経済逆説と組織崩壊のメカニズムをデータで解説するドキュメンタリー。（※個人の考察であり投資助言・報道ではありません）
```
*(Dịch nghĩa: Dù là đế chế hay doanh nghiệp, khoảnh khắc sụp đổ luôn có "lý do từ cấu trúc". Kênh tài liệu giải thích nghịch lý kinh tế lịch sử và cơ chế sụp đổ tổ chức bằng dữ liệu. ※Đây là phân tích tham khảo cá nhân, không phải tư vấn đầu tư hay cơ quan báo chí.)*

### 2.3. Mô Tả Kênh Đầy Đủ (YouTube Studio → Tùy chỉnh → Thông tin cơ bản)

```text
「崩壊の構造｜経済と組織のなぜ」へようこそ。
このチャンネルでは、歴史を動かした経済の逆説、大帝国・巨大企業の没落プロセス、そして組織が内側から崩れるメカニズムを、公開資料とデータをもとに論理的に解き明かします。

なぜ最強に見えた組織が、ある日突然機能不全に陥るのか。
なぜ豊かな国や産業が、過去の成功体験によって衰退へ向かうのか。
表面的なニュースや人物批判ではなく、「構造・インセンティブ・制度の歪み」という視点から1本のドキュメンタリーとして解説しています。

■ 主な3つのテーマ
1｜組織崩壊・企業没落の力学（組織論）
歴史的な企業・組織の失敗事例から、硬直化や意思決定ミスが生まれる構造を検証します。

2｜歴史を変えた経済の逆説
「なぜ逆の結果になったのか？」という歴史・経済のパラドックスを因果関係で整理します。

3｜バブル・産業構造の転換点
資産バブル、技術転換、人口・サプライチェーンの変化が産業全体を作り変えた節目を解説します。

■ コンテンツ制作ポリシーと免責事項
・本チャンネルの動画は、歴史的経緯や公的データ・公開資料に基づく独自の解説・考察コンテンツです。報道機関・公的機関の公式見解を代表するものではありません。
・特定の企業・個人に対する誹謗中傷を目的としたものではなく、過去の公開事例を構造研究の題材として扱っています。
・取り上げる経済・市場・産業データに関する内容は情報提供および教養目的であり、特定の金融商品や投資行動を推奨・助言するものではありません。
```

**Bản dịch tiếng Việt đầy đủ (để đối chiếu):**
> Chào mừng bạn đến với **崩壊の構造｜経済と組織のなぜ** *(Cấu trúc Sụp đổ | Tại sao của Kinh tế & Tổ chức)*.
> Kênh này lý giải một cách logic, dựa trên tư liệu công khai và số liệu thực tế, các nghịch lý kinh tế từng xoay chuyển lịch sử, quá trình suy tàn của những đế chế và tập đoàn lớn, cũng như cơ chế khiến một tổ chức sụp đổ từ bên trong.
>
> Vì sao một tổ chức tưởng như hùng mạnh nhất lại đột ngột tê liệt? Vì sao những quốc gia hay ngành công nghiệp thịnh vượng lại trượt dốc chính bởi kinh nghiệm thành công trong quá khứ? Thay vì tin tức bề nổi hay công kích cá nhân, chúng tôi bóc tách câu chuyện dưới góc nhìn "cấu trúc, động lực khuyến khích và độ lệch thể chế" trong từng tập tài liệu.
>
> **3 chuyên đề chính:**
> 1. Động lực sụp đổ tổ chức & doanh nghiệp (Tổ chức học): Kiểm chứng cấu trúc gây cứng nhắc và sai lầm ra quyết định từ các thất bại lịch sử.
> 2. Nghịch lý kinh tế làm thay đổi lịch sử: Hệ thống hóa chuỗi nhân-quả của các nghịch lý "tại sao kết quả lại đảo ngược?".
> 3. Bong bóng & bước ngoặt cấu trúc công nghiệp: Giải mã các điểm gãy khi bong bóng tài sản, chuyển dịch công nghệ và chuỗi cung ứng tái định hình cả ngành.
>
> **Chính sách nội dung & Miễn trừ trách nhiệm:**
> - Video là nội dung phân tích, bình luận độc lập dựa trên tiến trình lịch sử, dữ liệu công khai và tài liệu tham khảo; không đại diện cho cơ quan báo chí hay cơ quan công quyền.
> - Không nhằm mục đích công kích hay phỉ báng cá nhân, doanh nghiệp cụ thể; chỉ lấy các sự kiện lịch sử đã công khai làm đối tượng nghiên cứu cấu trúc.
> - Dữ liệu kinh tế, thị trường và ngành nghề chỉ phục vụ mục đích cung cấp thông tin và kiến thức, không phải khuyến nghị đầu tư hay tư vấn tài chính.

### 2.4. Từ Khóa Kênh (`Channel Keywords` trong YouTube Studio)

```text
経済解説,組織論,歴史解説,企業崩壊,経済史,ビジネスモデル,構造解説,バブル崩壊,逆説,産業史,組織崩壊,ドキュメンタリー,教養チャンネル,経営史
```

### 2.5. Danh Sách Phát (3 Playlists Khớp Đúng Tỷ Trọng `40% / 35% / 25%`)

1. **`組織崩壊・企業没落の力学` (`org_collapse_mechanics` — 40%)**
   - Mô tả: `組織や企業が内側から崩れる構造的要因と意思決定の罠を歴史事例から解説します。`
2. **`歴史を変えた経済の逆説` (`historical_econ_paradox` — 35%)**
   - Mô tả: `なぜ強国や帝国は繁栄の絶頂から衰退へ向かったのか。経済史のパラドックスを解き明かします。`
3. **`バブル・産業構造の転換点` (`macro_system_failure` — 25%)**
   - Mô tả: `金融バブルや技術・人口構造の変化が引き起こした産業の分岐点をデータで検証します。`

---

## 3. Nhận Diện Thị Giác, Bảng Màu & Concept Đồ Họa

### 3.1. Bảng Màu Editorial (Đã đồng bộ vào `src/thumbnail_builder.py`)

Tuân thủ nguyên tắc `broadcast-motion-director` (loại bỏ nền cyber xanh-đen, glow neon và bo góc thừa):

| Vai trò | Tên màu | Mã HEX | RGB | Ứng dụng |
|---|---|---|---|---|
| **Nền chính** | Charcoal Ink | `#12100F` | `(18, 16, 15)` | Nền Avatar, Banner, khung nền thẻ dữ liệu tối |
| **Nền thẻ phụ** | Warm Slate | `#1C1917` | `(28, 25, 23)` | Thẻ so sánh `versus_split`, bảng hồ sơ nhân vật/sự kiện |
| **Chữ chính** | Editorial Cream | `#F8F5F0` | `(248, 245, 240)` | Tiêu đề chính trên Thumbnail, phụ đề `Yu Gothic` |
| **Nhấn #1** | Brass Gold | `#EAB308` | `(234, 179, 8)` | Con số tỷ lệ/mốc năm đắt giá, đường gạch nhấn cấu trúc |
| **Nhấn #2** | Editorial Crimson | `#DC2626` | `(220, 38, 38)` | Điểm gãy, đường xu hướng suy giảm, từ khóa cảnh báo |

### 3.2. Bộ Tài Sản Hình Ảnh Kênh (`assets\hokai_keizai_jp\`)
- **Avatar (`1024x1024 px`):** [logo_avatar_1x1.png](file:///d:/social-video-pipeline/assets/hokai_keizai_jp/logo_avatar_1x1.png) — Tối giản kiểu tạp chí tài liệu kinh tế (*The Economist / Nikkei Visual*). Nền `#12100F` phẳng, hình học 3 khối cột trụ đứng bằng `#F8F5F0` trong đó khối giữa gãy nghiêng rõ rệt với vết cắt màu `#EAB308` và điểm nhấn `#DC2626` nhỏ; không nhét chữ nhỏ vào avatar để khi thu nhỏ `40x40 px` vẫn sắc nét.
- **Banner (`2560x1440 px`, vùng an toàn chữ ở `1546x423 px` chính giữa):** [banner_youtube_16x9.png](file:///d:/social-video-pipeline/assets/hokai_keizai_jp/banner_youtube_16x9.png) — Nền `#12100F` kèm đường căn lề mảnh kiểu bản vẽ phân tích kinh tế (không phát sáng neon), chính giữa là biểu tượng 3 cột gãy + tiêu đề **`崩壊の構造`** (`#F8F5F0`), thanh gạch 2 sắc `#EAB308` / `#DC2626`, dòng phụ **`組織論 ・ 経済史 ・ 産業構造のなぜ`** và handle **`@HokaiKozoJP`**.

### 3.3. Công Thức Thumbnail Nhật Bản (3 Tầng, `1280x720`)
- Tổng chữ hiển thị trên thumbnail giữ gọn **`9–13 ký tự` Kanji/Kana** cỡ cực lớn (không lặp nguyên văn tiêu đề video):
  - **Kicker (`2–4` từ):** Nhãn bối cảnh nhỏ trên cùng (VD: `組織崩壊の罠` / `歴史の逆説`)
  - **Highlight Metric:** Con số hoặc tỷ lệ gây tò mò tô vàng `#EAB308` (VD: `15年で逆転` / `黒字→破綻` / `9割が陥る罠`)
  - **Headline (`5–8` ký tự Nhật):** Mệnh đề chốt ngắn, tương phản trắng `#F8F5F0` viền đen dày + từ khóa nhấn đỏ `#DC2626` (VD: `なぜ崩れたのか？`)

---

## 4. Quy Chuẩn Sản Xuất & Ranh Giới Pháp Lý Nhật Bản

- **Độ dài & Nhịp Connected TV:** Video dài `16:9` đặt mục tiêu **`5,000–7,600` ký tự tiếng Nhật** (~16–24 phút ở tốc độ ~320 ký tự/phút), mở bằng nghịch lý ngay giây 0 (*タイパ*), chia 6 khối rõ ràng có điểm neo logic mỗi 3–4 phút (*なるほど*).
- **Giọng đọc & Phụ đề:** Test quy trình bằng `edge` (`ja-JP-KeitaNeural`, `rate: "+3%"`, fallback `ja-JP-NanamiNeural`), chuẩn hóa `-14 LUFS`, `bgm_mood: "editorial"`, font `Yu Gothic` ngắt câu chuẩn dấu câu Nhật (`。`, `、`, `？`). *Khuyến nghị YPP:* trước khi mở rộng bật kiếm tiền dài hạn, nâng cấp sang giọng đọc giàu sắc thái hơn (VOICEVOX bản quyền thương mại, ElevenLabs hoặc Gemini TTS) để tránh rủi ro *Inauthentic Content*.
- **Hình ảnh & Luật Bản quyền Nhật:**
  - Nhật Bản **không có "Fair Use"**: cấm tuyệt đối dùng clip anime, manga, TV Asahi/NHK/Fuji, J-Pop hoặc đọc chép Wikipedia (*コピペゆっくり解説*).
  - Bắt buộc `>= 65%` video B-roll quay thật sạch bản quyền (Pexels, Pixabay, Wikimedia Commons PD/CC-BY, YouTube CC kèm `source_credits`), ảnh tĩnh `<= 12%`, tối đa `2` ảnh/slide đứng liền nhau, cắt chuyển cảnh tối đa `5.5s/shot`.
  - Khi xuất hiện bản đồ: luôn dùng chuẩn quốc tế `map_standard: "international"`, `target_market: "ja"`, `show_vn_islands: false` qua `src/map_animator.py` / `src/doc_renderer.py`.
- **Luật Phỉ báng danh dự (`名誉毀損`):** Không chỉ trích cá nhân còn sống hay doanh nghiệp đang hoạt động bằng suy đoán chưa có kết luận chính thức; tập trung vào **nguyên nhân cấu trúc, dữ liệu lịch sử đã công khai, hoặc sự kiện đã kết thúc**.

---

## 5. 5 Ý Tưởng Tập Mở Màn (Từ Dữ Liệu Outlier Thực Tế)

1. **[Tập 1 — `org_collapse_mechanics`]** *Tại sao các đội ngũ từng mạnh nhất lại tự sụp đổ từ bên trong?* (Tham chiếu cấu trúc thành công từ `群れの科学` — `58.2K` views, `9.24x`; lồng ghép lý thuyết tín hiệu yếu & bẫy đồng thuận trong tổ chức).
2. **[Tập 2 — `historical_econ_paradox`]** *Châu Âu từng vượt Mỹ năm 2008: Sự thật đằng sau 15 năm hụt hơi?* (Chuyển hóa góc từ outlier Hàn `밤 깊은 역사` — `164.9K` views, **`652.02x`**, chưa auto-dub `ja`).
3. **[Tập 3 — `historical_econ_paradox`]** *Đế chế hàng hải đầu tiên thế giới (Bồ Đào Nha) đã mất vị thế vì cái bẫy kinh tế nào?* (Chuyển hóa góc từ hành lang `KO → JA` `세계사총람`, nhấn cơ chế độc quyền gia vị & nợ công hoàng gia).
4. **[Tập 4 — `macro_system_failure`]** *Vì sao cường quốc công nghiệp châu Âu đánh mất lợi thế năng lượng – xuất khẩu?* (Bám chủ đề đang hút view ở Nhật như `悪魔の資本主義` `26.3K` views, `6.6x`, mở rộng so sánh chuỗi cung ứng lịch sử).
5. **[Tập 5 — `org_collapse_mechanics`]** *Khi đế chế bán lẻ / công nghệ lớn bị "lời nguyền của kẻ dẫn đầu" đánh bại* (Nghiên cứu các trường hợp lịch sử đã khép như Kodak / Blockbuster / Nokia theo mô hình động lực khuyến khích nội bộ).
