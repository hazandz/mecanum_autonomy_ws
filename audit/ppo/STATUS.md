# Bàn giao PPO · 26/12/2026

Bản đọc phục vụ Workspace. [Danh mục nguồn và kết quả](SOURCE_INDEX.tsv) có 1084 mục, 20,994,451 byte trước tài liệu chỉ dẫn. [Các tệp loại riêng](OMISSIONS.tsv) ghi tên tương đối theo mốc, lược hậu tố thư mục job. [Bảng lịch sử](HISTORY.tsv) giữ nguyên bảng R2.

## Đọc theo mốc

- [C18-R1 · Môi trường 2D](../../EXP_C2_v1_1/PPO_C2_18_R1_cc66b61d870b25df0d168057e00742f1/round1/proxy.py)
- [C34 · Thí nghiệm](../../EXP_C2_v1_1/PPO_C2_34_a0bc2c66190552c3c72df3cbbd2f6d57/v0/experiment.py)
- [C35-R2 · Đánh giá](../../EXP_C2_v1_1/PPO_C2_35_R2_186453c59901dcf9a21188eb854b8a52/evaluate1.py)
- [C39 · Hybrid](../../EXP_C2_v1_1/PPO_C2_39_936af04f636be7f377ac171773e35147/candidate.py)
- [C44 · Clearance Guard](../../EXP_C2_v1_1/PPO_C2_44_57368d153138701038b0b994f3691d2d/clearance.py)
- [C45-R1 · Precision Approach](../../EXP_C2_v1_1/PPO_C2_45_R1_e843331690161f64fb6a72915c77554b/precision.py)
- [C46 · Mã điều phối](../../EXP_C2_v1_1/PPO_C2_46_b32e92c3a2740ee671cb2ab43954ca29/once.py)
- [C46 · Luật tính điểm](../../EXP_C2_v1_1/PPO_C2_46_b32e92c3a2740ee671cb2ab43954ca29/score.py)
- [C46 · Bảng kết quả](../../EXP_C2_v1_1/evidence/PPO-C2-46-b32e92c3a2740ee671cb2ab43954ca29/rows.csv)
- [C46 · Báo cáo](../../EXP_C2_v1_1/evidence/PPO-C2-46-b32e92c3a2740ee671cb2ab43954ca29/report.md)
- [C47-R1 · Thiết kế](../../EXP_C2_v1_1/evidence/PPO-C2-47-R1-62dd95c09a6d48367daadcb4e6f97a8f/INTEGRATION_DESIGN.md)
- [C48 · Hợp đồng](../../EXP_C2_v1_1/evidence/PPO-C2-48-8167b359fcc7407a463185fa42eb747c/CONTRACT_MATRIX.md)
- [C48 · Báo cáo](../../EXP_C2_v1_1/evidence/PPO-C2-48-8167b359fcc7407a463185fa42eb747c/REPORT.md)

C46 ghi nhận 40/40 trong mẫu theo tiêu chí chính. Chỉ 17/40 giữ lệnh phát bằng 0 liên tục ít nhất một giây theo tiêu chí nghiêm ngặt. Không suy rộng thành dừng theo vận tốc đo. C47-R1 ở DESIGN_REVIEW_WITH_BLOCKERS. C48 ở CONTRACT_REVIEW_BLOCKED. PASS_STATIC_AUDIT chỉ áp dụng cho bộ tài liệu lịch sử đóng băng. D1/D2 vẫn mở.

## Xuất xứ

- G gồm 144 tệp chọn từ mecanum_nav_rl tại e9e1cc0244e0026d36d6957ee98b175b567da573. Giữ đường dẫn gốc, gồm cấu hình PPO, quan sát, hành động, thưởng, vòng đời, kịch bản và kiểm thử liên quan. Bỏ 1090 đường dẫn khác của cây cha khỏi cây bàn giao. Nhánh này chỉ chứa phần trích phục vụ đọc.
- X gồm 478 tệp nguồn, script và cấu hình nghiên cứu ngoài Git theo danh sách R1/R2. E gồm 461 bảng, tài liệu và kết quả, trong đó có 253 tệp COMPLETE.json tham chiếu checkpoint. Cả hai giữ đường dẫn tương đối dưới EXP_C2_v1_1. Mỗi thư mục C2 thuộc mốc ghi trên tên. Các bản trước và bản sửa được giữ tách biệt.
- H là một bảng tổng hợp lịch sử từ R2. Ba tệp chỉ dẫn mới gồm STATUS.md, SOURCE_INDEX.tsv và OMISSIONS.tsv. Bảng chỉ mục không đếm ba tệp này.

## Giới hạn

Số loại dưới đây tính theo 530 dòng nguồn và 2.166 dòng ngoài nguồn của R2 cùng các tệp G bị lọc riêng. Không kiểm kê lại toàn bộ. Các nhóm loại trừ lẫn nhau trong danh sách này.

- 15 · Bản diff gốc
- 14 · Hồ sơ nội bộ hoặc quyền chạy
- 975 · Log, trạng thái, trace hoặc ngoài bảng kết quả
- 2 · Loại phòng ngừa · khác
- 2 · Loại phòng ngừa · phiên
- 1 · Loại phòng ngừa · phiên, khác
- 10 · Loại phòng ngừa · phiên, quyền
- 2 · Loại phòng ngừa · phiên, quyền, riêng, khác
- 19 · Loại phòng ngừa · phiên, riêng, khác
- 4 · Loại phòng ngừa · quyền
- 7 · Loại phòng ngừa · riêng
- 1 · Loại phòng ngừa · riêng, khác
- 622 · Nhị phân, checkpoint hoặc trace nén
- 77 · Vượt 2 MiB
- 9 · Định danh phiên R2

Trong bảng loại, “phiên” gồm định danh phiên hoặc tham chiếu trạng thái Bridge, “quyền” gồm thông tin có khả năng liên quan phê duyệt, “riêng” gồm đường dẫn ngoài phạm vi hoặc địa chỉ liên hệ, “khác” gồm tham chiếu tiến trình hoặc dữ liệu hệ thống nội bộ trong báo cáo. Cờ phòng ngừa không khẳng định tệp có bí mật.

Các đường dẫn cục bộ gắn với nghiên cứu có thể còn trong bản gốc. Bản trích giữ nguyên byte, kể cả khoảng trắng. Thiếu một số pins.py, mã kiểm tra liên quan phiên, hồ sơ nội bộ, trọng số, dữ liệu RNG và trace. Không thể giả định chạy lại độc lập. Không có workflow, gói cấp quyền chạy hoặc dữ liệu ánh xạ riêng của R2 trong cây mới.

Đây là bàn giao tư liệu có sẵn. Không có kiểm toán kỹ thuật mới, kết quả mới hay quyết định nghiệm thu. R1, R2 và lần kiểm tra riêng trước đó giữ trạng thái lịch sử. RUNTIME_NOT_APPROVED.
