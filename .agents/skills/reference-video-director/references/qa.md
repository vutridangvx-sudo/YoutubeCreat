# QA gates và vòng sửa

## Gate cứng (bất kỳ lỗi nào đều chặn PASS)
- G0 Reference: profile VERIFIED có evidence timestamp, độ phủ, nguồn; hoặc user yêu cầu demo độc lập được ghi PROVISIONAL.
- G1 Claims: mỗi claim định lượng/sự kiện có nguồn đáng tin cậy, đúng kỳ, đơn vị, địa điểm, lời đọc không suy diễn. Không giả mạo footage.
- G2 Rights: tất cả asset và phụ thuộc có quyền hợp lệ, hash và evidence; credit đầy đủ. Không có license unknown, phạm vi không phù hợp, hoặc điều kiện chưa thực hiện.
- G3 Timeline: coverage 100% trong dung sai frame, narration thật, không khoảng đen, tràn source, shot mismatch, footage chưa xem. Validator pass không phải visual/legal QA.
- G4 Render: có file thực, ffprobe đọc được, đúng chiều, fps, streams, duration; không frame lỗi, watermark trái phép, clipping hoặc caption/label bị cắt.
- G5 Originality: script, kết cấu lập luận, đồ họa, palette nhận diện và assets không sao chép video/kênh mẫu. Kiểm rủi ro reused/inauthentic content, không cam kết YPP.

## Điểm chất lượng (đề xuất, không phải số đo nguồn)
- Semantic & narrative alignment: 30; hình phải diễn giải đúng ý, đặc biệt action và bối cảnh.
- Storytelling & pacing: 20; mỗi shot có lý do, nhịp thay đổi theo đoạn.
- Graphic clarity/data integrity: 20; font, label, đơn vị, nguồn, motion hợp lý.
- Visual consistency/technical: 15; màu, crop, ổn định, không artefact.
- Audio: 10; VO rõ, khớp hình, nhạc hợp lý.
- Local relevance: 5; ngôn ngữ, bối cảnh, văn hóa phù hợp.

Ngưỡng đề xuất 85/100, không nhóm nào dưới 60% điểm của nhóm. Không tự chấm nếu không xem file; dùng N/A và không ghi PASS. Xem ở tốc độ bình thường, dừng ở shot lỗi, xem từng shot, mobile-size; kiểm trước/sau từng cut, đoạn đồ họa và các claim quan trọng. Đo bằng probe và nghe thực; không chỉ đọc metadata. Báo issue gồm severity, shot_id, time, observed, expected, action, status. Sửa shot lỗi theo ID, giữ shot đã duyệt, re-render phần hoặc toàn file nếu cần, kiểm lại mốc hai bên. Tối đa 3 vòng mặc định rồi ghi blocker rõ. Không tự upload.
