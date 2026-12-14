# Kịch Bản Mẫu Visual Cue Sheet — Góc Nhìn Của Vũ

Đây là mẫu kịch bản `.md` nối trực tiếp vào `src/doc_builder.py` thông qua mục **Visual Cue Sheet**.

## Visual Cue Sheet

```json
{
  "project_name": "Markdown_CueSheet_Sample",
  "aspect_ratio": "16:9",
  "scenes": [
    {
      "scene_id": "md_01",
      "act": "HỒI I",
      "type": "chart",
      "duration": 5.0,
      "narration": "So sánh tốc độ tăng trưởng chi phí mặt bằng và doanh thu bán lẻ.",
      "spec": {
        "chart_type": "bar",
        "title": "Tăng trưởng chi phí mặt bằng vs Doanh thu",
        "subtitle": "Chỉ số quy đổi năm 2021 = 100",
        "x_labels": ["2021", "2022", "2023", "2024", "2025"],
        "unit": "",
        "series": [
          {"name": "Giá thuê mặt bằng", "values": [100, 114, 128, 141, 152], "color": "#EF4444"},
          {"name": "Doanh thu cửa hàng", "values": [100, 108, 112, 116, 119], "color": "#38BDF8"}
        ],
        "highlight_point": {"index": 4, "color": "#F59E0B"},
        "callout_text": "Chi phí thuê tăng nhanh gần gấp 3 tốc độ doanh thu",
        "source": "Khảo sát thị trường bán lẻ đô thị"
      }
    }
  ]
}
```
