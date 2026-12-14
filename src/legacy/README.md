# Legacy & Single-Episode Scripts (`src/legacy/`)

Các file trong thư mục này được lưu trữ để giữ lịch sử tham khảo, **không thuộc lõi dùng chung hiện tại** của `D:\social-video-pipeline`:

| File | Mục đích cũ | Thay thế chuẩn hiện tại |
| :--- | :--- | :--- |
| `fetch_vinaxuki_assets.py`, `vinaxuki_pipeline.py`, `vinaxuki_scenes.py` | Script dựng riêng một tập Vinaxuki trước khi tách kiến trúc đa kênh | `src/studio_pipeline.py` + `src/video_builder.py` |
| `prepare_cinema_short.py` | Script chuẩn bị short cinema thử nghiệm riêng lẻ | `src/video_builder.py` + `src/shot_asset_hunter.py` |
| `trend_radar.py` | Bản quét trend đời đầu | `src/niche_arbitrage_scanner.py` + `src/trend_forecaster.py` |
| `qa_verify.py` | Kiểm tra QA cũ cho `doc_builder` / `vinaxuki` | `src/post_render_qa.py` + `src/visual_matcher.py` |
| `align_srt.py` | Căn chỉnh SRT đời cũ | `src/word_aligner.py` + `src/video_builder.py` |
| `config_loader.py` | Bộ nạp YAML cũ cho luồng Vinaxuki | `src/channel_manager.py` (`load_channel_dna`) |
