# Playbook Xuất Bản YouTube, Metadata SEO & Companion Kit (`D:\social-video-pipeline`)

> Tài liệu tham chiếu chi tiết được tách từ [`AGENTS.md`](../../AGENTS.md) theo nguyên tắc **Progressive Disclosure** (`writing-for-agents`). Khi sản xuất bất kỳ video nào (`16:9` hoặc `9:16`), hoàn tất đầy đủ các hạng mục dưới đây để [`src/youtube_metadata.py`](../../src/youtube_metadata.py) và [`src/packaging_guard.py`](../../src/packaging_guard.py) chấm đạt chuẩn.

---

## 1. Tiêu Đề Video (`title_options`)

- **Số lượng:** Tối thiểu **3 phương án tiêu đề** A/B Testing trong `script_draft.json` / `script_plan.json`, xuất ra mục `1. Tiêu đề Video` trong `post_package.md`.
- **Độ dài & CTR:**
  - Trần cứng YouTube: `≤ 100` ký tự.
  - Độ dài vàng: **`50–65` ký tự** cho chữ Latin (`vi`, `pl`, `de`, `en`, `id` — tối đa nên `≤ 70` ký tự để tránh cắt chữ trên mobile), hoặc **`22–38` ký tự** cho tiếng Nhật (`ja`).
  - Đặt từ khóa chính hoặc móc nghịch lý ngay **40 ký tự đầu**; **bổ trợ** cho Thumbnail chứ không lặp nguyên văn chữ trên ảnh bìa.
- **Quy chuẩn sạch:** Tránh dấu ngoặc nhọn (dùng `→`, `≥`, `≤` thay thế), tránh ALL CAPS toàn câu, tránh spam `!!!???`, không nhét `#hashtag` vào giữa tiêu đề, không clickbait sai sự thật làm sụt AVD, không dùng từ mạo danh báo chí theo NĐ 147/2024 (*Bản tin, Thời sự, Phóng viên, Thông tấn*), và không nhắc tên nền tảng đối thủ (*TikTok, CapCut, Douyin...*).

---

## 2. Mô Tả Video (`video_description`, `caption`, `hashtags`, `pinned_comment`)

- **`video_description` (`≤ 5.000` ký tự, lý tưởng `600–2.200` ký tự):**
  1. **2 dòng đầu "Above the Fold" (`120–160` ký tự đầu):** Viết tự nhiên chứa từ khóa chính + giá trị cốt lõi (hiển thị ngay ở kết quả tìm kiếm và trước nút *Thêm*).
  2. **Đoạn bối cảnh:** Dệt tự nhiên các thực thể/chủ đề khớp với lời thuyết minh (Transcript) để YouTube nhận diện đúng tệp khán giả.
  3. **Chapters (Mốc thời gian cho video ≥ 2 phút):** Bắt đầu tại `00:00`, tối thiểu 3 mốc tăng dần, mỗi chương ≥ 10 giây, tên chương có từ khóa nội dung.
  4. **Miễn trừ trách nhiệm** đúng NĐ 147/2024 + **3–5 `hashtags`** đặt ở dòng cuối cùng (YouTube hiện tối đa 3 hashtag trên tiêu đề và hủy toàn bộ nếu trên 60).
- **`caption`:** Mô tả ngắn gọn 1–3 câu cho YouTube Shorts / TikTok / Facebook Reels.
- **`pinned_comment`:** Câu hỏi chọn phe hoặc gợi ý thảo luận kèm 1 dòng mời khán giả để lại bình luận / yêu cầu chủ đề cho tập tiếp theo (hỗ trợ [`src/comment_hub.py`](../../src/comment_hub.py) phân loại tự động vào `topic_request`).
- **Quy chuẩn sạch:** Dùng `→`, `≥`, `≤` hoặc chữ *"hơn"*, *"dưới"* thay cho ngoặc nhọn; không nhồi danh sách từ khóa/tag ngăn cách dấu phẩy vào Mô tả (tránh vi phạm chính sách *Spam, Deceptive Practices & Scams*); không để ký tự markdown thừa (`*`, `_`, `~`, `` ` ``, `{`, `}`); không gắn tên người nổi tiếng/trend không liên quan.

---

## 3. Thẻ YouTube (`youtube_tags`)

- Khai báo mảng `"youtube_tags": ["...", "..."]` trong `script_draft.json` / `script_plan.json` khi video có tên riêng, thương hiệu, từ dễ gõ sai chính tả, bản không dấu tiếng Việt, từ viết tắt hoặc chủ đề tìm kiếm dài hạn (Evergreen). [`src/video_builder.py`](../../src/video_builder.py) tự xuất riêng mục copy-paste cho ô **Thẻ (Tags)** trong `post_package.md`.
- Nghiên cứu từ khóa tìm kiếm (YouTube Autocomplete), học công thức tiêu đề đối thủ và trích lọc bộ thẻ sạch an toàn (`≤ 450` ký tự, tự loại tên kênh đối thủ & ký tự cấm) qua [`src/youtube_seo_intel.py`](../../src/youtube_seo_intel.py) hoặc:
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" seo-research --channel <id> --topic "<chủ đề>"
  ```
- **Quy chuẩn:** **5–12 thẻ sát chủ đề**, tổng ngân sách **≤ 450 ký tự** (trần cứng YouTube **500 ký tự** tính cả dấu phẩy và dấu ngoặc kép ngầm quanh cụm nhiều từ); không dùng dấu `#`, không chứa dấu phẩy `,` bên trong một thẻ, không gắn tên kênh lớn/trend không liên quan, và giữ tách biệt hoàn toàn với ô Mô tả.

---

## 4. Thumbnail & Chuẩn Packaging CTR

- Tự động kích hoạt [`.agents/skills/youtube-packaging-director/SKILL.md`](../../.agents/skills/youtube-packaging-director/SKILL.md) khi soạn `title_options` và khối `thumbnail`:
  - Nguyên tắc **0,5 giây**: tối đa **3–6 từ** toàn ảnh bìa, **2–3 tầng chữ**.
  - **Tách vai Tiêu đề ↔ Thumbnail:** tỷ lệ trùng nội dung (`overlap`) **dưới 35%**.
  - **Bỏ hẳn `subline` chữ nhỏ trên 16:9** (để `""`).
- Khai báo khối `"thumbnail"` ngay từ `script_draft.json` / `script_plan.json`:
  ```json
  "thumbnail": {
    "kicker": "TÊN CHỦ THỂ 1-2 TỪ (HOẶC ĐỂ TRỐNG)",
    "highlight_metric": "CON SỐ/TỶ LỆ ĐẮT GIÁ (VD: 5x20, 73%, $5.259)",
    "headline": "KẾT CỤC SỐC 2-4 TỪ BỔ TRỢ TIÊU ĐỀ (KHÔNG LẶP TIÊU ĐỀ)",
    "subline": ""
  }
  ```
- Kiểm định tự động trước khi dựng ảnh bìa (điểm Packaging CTR bắt buộc **`≥ 80/100`**):
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\packaging_guard.py" --plan "<path>\script_plan.json"
  ```
- [`src/video_builder.py`](../../src/video_builder.py) tự gọi [`src/thumbnail_builder.py`](../../src/thumbnail_builder.py) xuất:
  - `thumbnail_16x9.jpg` (`1280×720`, dung lượng `< 2 MB`) cho `long_16x9`.
  - `thumbnail_9x16.jpg` (`1080×1920`, tôn trọng safe-zone Shorts/Reels/TikTok) cho `short_9x16`.
- Khi cần hình nền sáng tạo riêng: dùng subagent `image-generator` tạo **ảnh nền không chữ (text-free)** rồi ghép chữ chuẩn font cục bộ (như `BeVietnamPro-Black.ttf` cho Tiếng Việt) qua:
  ```powershell
  & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\thumbnail_builder.py" --plan "<path>\script_plan.json" --bg-image "<path_anh_nen>"
  ```
- **Nghiệm thu trực quan bắt buộc:** Dùng `read_file` xem lại ảnh thumbnail thật (kèm Squint Test ở cỡ nhỏ `160×90px`) để kiểm tra lỗi dấu, độ tương phản, tiết chế màu đỏ `75/20/5` và bố cục trước khi bàn giao.

---

## 5. Danh Mục Video & 5 Thông Số Cột Phải YouTube Studio

Tự động kiểm định qua [`src/youtube_metadata.py`](../../src/youtube_metadata.py) và xuất mục `3b` trong `post_package.md`:

1. **Danh mục Video (`youtube_category` → `Hiện thêm → Danh mục`):**
   - Lấy theo `pipeline_profile.youtube_category` của kênh (hoặc ghi đè từng tập qua `"youtube_category"` trong `script_plan.json`).
   - **Nhóm Kinh tế / Bình luận / Bản đồ / Tài chính gia đình** (`goc_nhin_vu`, `hokai_keizai_jp`, `map_keizai_jp`, `mapa_ekonomii_pl`, `rozsadny_portfel_pl`, `klartext_kasse_de`): Chọn **`Giáo dục (Education — ID 27)`** kèm *Loại video Giáo dục* (`Tổng quan về khái niệm` hoặc `Ứng dụng thực tế`) để mở khóa `Câu đố vui`, tối ưu tệp quảng cáo RPM cao và tránh giới hạn `$ vàng` / xung đột ranh giới báo chí của `Tin tức và chính trị (ID 25)` *(riêng tập thuần AI/phần cứng trên `goc_nhin_vu` tự chuyển sang `Khoa học và công nghệ`)*.
   - **Nhóm Khoa học Vũ trụ / Công nghệ / Kỹ thuật Khí tài** (`kosmos_nauka_pl`, `kosmos_wissen_de`, `tech_decode`, `conflict_osint`, `conflict_osint_jp`): Chọn **`Khoa học và công nghệ (Science & Technology — ID 28)`**.
2. **Chế độ hiển thị (`publish_schedule` → `Đã lên lịch`):**
   - Mặc định chọn **`Đã lên lịch (Scheduled)`**, tắt `Premiere` (trừ khi có kế hoạch trực live chat), lên lịch trước tối thiểu `1–2` tiếng và quy đổi rõ **khung giờ vàng thị trường đích (`vi` / `ja` / `pl` / `de`) sang giờ Việt Nam (`UTC+7`)**.
   - Kênh có `publish_policy.schedule` trong JSON dùng lịch riêng đó; kênh bật `publish_policy.require_human_approval` (hoặc `review-policy --set-global on`) chỉ upload được sau `youtube_publisher.py approve` — xem [`src/publish_review_queue.py`](../../src/publish_review_queue.py) và README mục 3.
3. **Phụ đề (`subtitles.srt`):**
   - Mọi bản build đều xuất `subtitles.srt` sạch (đã khôi phục ký tự `%`, `$`, `€`, `¥`, `°C` hoặc Kanji gốc) kèm đường dẫn trong `post_package.md` để tải lên mục **`Phụ đề` (`With timing`)** trên YouTube Studio (kể cả kênh Nhật đã đốt telop nhằm tối ưu lập chỉ mục & dịch tự động).
4. **Màn hình kết thúc (`end_screen` — `5–20s` cuối cho Video Dài `16:9` `≥ 25s`):**
   - Tự tính khung `[MM:SS – MM:SS]` cuối theo `duration_s` thật, gợi ý tối đa `2–3` phần tử (`Video phù hợp nhất với người xem` + `Danh sách phát/Video cùng Pillar` + `Đăng ký`). Với `short_9x16`, thay bằng gắn **`Video có liên quan (Related video)`**.
5. **Thẻ thông tin chữ `(i)` (`info_cards` — tách biệt với ô `youtube_tags`):**
   - Tối đa `5` thẻ (khuyến nghị `1–2` thẻ trên tập dài), đặt **sau giây thứ `45`** (ưu tiên `45%–85%` thời lượng tại điểm chuyển chương); `teaser_text` và `custom_message` **bắt buộc `≤ 30` ký tự**, văn bản sạch không ngoặc nhọn.
6. **Câu đố vui (`video_quizzes` — Video Elements cho tập dài `16:9`):**
   - Khuyến nghị soạn **`1–2` câu đố trắc nghiệm** trong `script_draft.json` / `script_plan.json` cho nhóm phân tích/kinh tế/bản đồ/tài chính *(kênh nghe ngủ `kosmos_nauka_pl`, `kosmos_wissen_de` tắt giữa/cuối bài để không làm giật mình người ngủ)*.
   - Định dạng chuẩn: `time` (`MM:SS`), `question` (`≤ 120–150` ký tự), `options` (`2–4` đáp án, mỗi đáp án cứng **`≤ 80` ký tự**, tối ưu `≤ 65` ký tự), `correct_index` (`0..3`), `explanation` (**`≤ 500` ký tự**), tuyệt đối sạch ký tự cấm *(vì YouTube Studio không cho sửa chữ Câu đố vui sau khi bấm Lưu)*.

---

## 6. Chuẩn Kết Bài 2 Nhịp & Nút Đăng Ký Nổi Cho Video Dài `16:9` (`10–15s` Cuối, End-Screen Safe)

Áp dụng cho nhóm kênh Phân tích / Kinh tế / Bản đồ / Tài chính / Công nghệ (`goc_nhin_vu`, `hokai_keizai_jp`, `map_keizai_jp`, `doboku_shikumi_jp`, `mapa_ekonomii_pl`, `rozsadny_portfel_pl`, `klartext_kasse_de`, `tech_decode`, `conflict_osint`, `conflict_osint_jp`, `otonano_tomoshibi_jp`):

1. **Nhịp 1 — Câu hỏi chốt / Thước đo tranh luận** (hoặc chi tiết chốt thực địa với kênh OSINT/kỹ thuật): Đặt **trước** lời cảm ơn để giữ tương tác đến giây cuối.
2. **Nhịp 2 — Cảm ơn + Nhắc bấm Thích gắn giá trị lưu trữ + Mời bình luận & Đăng ký kênh (`5–8 giây cuối cùng`):** Ngắn gọn, điềm tĩnh, lịch sự đúng văn phong kênh (tuyệt đối tránh văn mẫu cầu xin bấm chuông / spam *"like share ấn chuông"*), gắn nút `Like` (`高評価` / `łapka w górę` / `Daumen hoch`) với lợi ích lưu lại bảng tính/dữ kiện để xem lại khi cần:
   - **Thị trường Việt Nam (`vi` — `goc_nhin_vu` xưng *tôi – bạn*):** *"Nếu bảng tính và góc nhìn này hữu ích để đối chiếu lại khi cần, bạn hãy bấm thích video, để lại bình luận bên dưới và đăng ký kênh để không bỏ lỡ các tập sau. Cảm ơn bạn đã theo dõi."*
   - **Thị trường Nhật Bản (`ja` — `hokai_keizai_jp`, `map_keizai_jp`, `doboku_shikumi_jp`, `conflict_osint_jp` chuẩn `です・ます調`):** *"今回の試算や構造整理が参考になりましたら、後で見返せるよう高評価とチャンネル登録もよろしくお願いします。ご意見や取り上げてほしいテーマがあれば、ぜひコメント欄でお知らせください。ご視聴ありがとうございました。"*
   - **Thị trường Ba Lan (`pl` — `mapa_ekonomii_pl`, `rozsadny_portfel_pl`):** *"Jeśli te wyliczenia pomogą Wam sprawdzić własne rachunki, zostawcie łapkę w górę, napiszcie swoją opinię w komentarzu i zasubskrybujcie kanał, aby nie przegapić kolejnych odcinków. Dziękuję za oglądanie."*
   - **Thị trường Đức/DACH (`de` — `klartext_kasse_de` ngôi *Du-Form*):** *"Wenn dir diese Rechnung beim Prüfen deiner eigenen Unterlagen hilft, lass gern einen Daumen hoch da, schreib deine Gedanken in die Kommentare und abonniere den Kanal. Danke fürs Zuschauen."*
3. **Miễn chèn vào giọng đọc (`voiceover`):**
   - **Video Ngắn (`short_9x16`):** Không thêm lời cảm ơn hay kêu gọi đăng ký dài vào cuối voiceover để giữ vòng lặp `AVP > 70%` (chỉ đặt ở `pinned_comment`).
   - **Kênh Nghe ngủ / Vũ trụ sâu (`kosmos_nauka_pl`, `kosmos_wissen_de`):** Giữ kết trầm lắng yên tĩnh, không kêu gọi bình luận/đăng ký bằng giọng đọc (chỉ đặt trong `pinned_comment` / `video_description`).
4. **Nút Đăng Ký Nổi Ở Góc Video (`subscribe_corner_badge` — [`src/subscribe_badge.py`](../../src/subscribe_badge.py)):**
   - **Mặc định bật** trên mọi video dài `16:9` (tự động tắt trên `short_9x16` và kênh nghe ngủ `kosmos_nauka_pl`, `kosmos_wissen_de` / `audio_first_ambient`).
   - **Huy hiệu Logo Kênh Nổi Bật:** Dùng trực tiếp **logo tròn `assets/<channel_id>/logo_avatar_1x1.png`** phóng nét tâm (`logo_zoom: 1.25`), đóng vòng viền sáng tương phản cao (`accent_color` vàng/lam của kênh) + chấm tròn `+` Đỏ Đất `#C84B31` ở mép dưới-phải huy hiệu + viên thuốc kính mờ tối (`rgba(13, 18, 26, 0.91)`) kèm nhãn bản địa hóa (`Đăng ký` / `チャンネル登録` / `Subskrybuj` / `Abonnieren` / `Subscribe`).
   - **Đồng bộ YouTube Studio Branding Watermark (`150×150` PNG):** Mỗi kênh có sẵn `assets/<channel_id>/watermark_150x150.png` và đẩy thẳng lên YouTube API qua `python src/youtube_publisher.py set-watermark --all-oauth` (hoặc `--channel <id>`).
   - **Tùy chỉnh trong `config/channels/<id>.json` (`visual_and_editing_rules.subscribe_corner_badge`) hoặc `script_plan.json` (`subscribe_corner_badge`):**
     ```json
     "subscribe_corner_badge": {
       "enabled": true,
       "enabled_short": false,
       "corner": "bottom_right",
       "display_mode": "always",
       "logo_path": "assets/<channel_id>/logo_avatar_1x1.png",
       "watermark_path": "assets/<channel_id>/watermark_150x150.png",
       "accent_color": "#F59E0B",
       "logo_zoom": 1.25,
       "opacity": 0.92,
       "margin_x": 36,
       "margin_y": 32
     }
     ```
     Hỗ trợ `corner`: `bottom_right` | `bottom_left` | `top_left` | `top_right`; `display_mode`: `always` (hiện xuyên suốt) | `periodic` (nhắc lại theo chu kỳ đầu/giữa/cuối) | `outro` (chỉ hiện `18s` cuối).

---

## 7. Gói Nội Dung Đi Kèm (`Companion Kit`: `social_posts.md` + Teaser Short `9:16`)

Tuân thủ chính sách `pipeline_profile.companion_kit` trong `config/channels/<channel_id>.json` qua [`src/companion_kit.py`](../../src/companion_kit.py):

- **Bộ bài đăng ngắn (`<episode_root>\social_posts.md` — `short_posts_policy: "always"` trên mọi kênh active):**
  - Khai báo khối `"companion_posts"` trong `script_plan.json` hoặc chạy:
    ```powershell
    & "D:\social-video-pipeline\.venv\Scripts\python.exe" "D:\social-video-pipeline\src\studio_pipeline.py" companion --channel <id> --run-dir "<episode_root>" --write-posts
    ```
  - Xuất sẵn: **(a) YouTube Community Text Post**, **(b) YouTube Community Poll** (`2–4` lựa chọn, mỗi lựa chọn cứng `≤ 65` ký tự), và **(c) bài đăng ngắn mạng xã hội theo thị trường** (`vi`: Facebook ngắn + Threads `≤ 500` ký tự; `ja`: X/Twitter `≤ 280` weighted chars; `pl` / `de`: Facebook ngắn + X/Twitter `≤ 280` weighted chars).
- **Video Teaser Short `9:16` (`<episode_root>\short\final_short.mp4` + `short\post_package.md`):**
  - `companion_short_policy: "required"` *(nhóm kênh Kinh tế / Bình luận / Bản đồ / Tài chính)*: Dựng 1 Teaser Short `9:16` (`~35–65s`) dùng chung kho `<episode_root>\sources\` hợp lệ, chỉ bóc **1 con số / 1 cái bẫy đắt giá nhất** (không lộ sạch kết bài tập dài) và kèm hướng dẫn gắn **`Related video`** trong YouTube Studio trỏ thẳng về tập `16:9`.
  - `companion_short_policy: "optional_sleep_safe"` *(kênh Nghe ngủ / Vũ trụ sâu)*: Chỉ tạo `social_posts.md`, không tự dựng Shorts cắt nhanh làm nhiễu tệp khán giả nghe ngủ 15–30 phút.
  - `companion_short_policy: "on_demand"` *(kênh standby / chuyên biệt)*: Khởi tạo khi cần bằng `--scaffold-short`.
