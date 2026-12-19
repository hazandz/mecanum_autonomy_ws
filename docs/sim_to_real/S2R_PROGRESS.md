# S2R · Tiến độ chuyển giao từ mô phỏng sang robot thật

**2026-12-19T23:17:00+07:00 · ICT · S2R-AUTO-01 · hồ sơ candidate offline**

Mục tiêu là so sánh PPO hoặc Hybrid với Nav2 DWB trên cùng điều kiện kiểm chứng. Checkpoint đã tiếp nhận gần nhất là AUTO-00 PARTIAL. AUTO-01 ghi lại dữ liệu có thể kiểm lại và việc còn thiếu. Giữ nguyên trạng thái canonical.

| Mốc | Định danh |
| --- | --- |
| Nguồn | `integration/implementation` |
| Commit nguồn | `3fbfb42acd79d0ab1a14f407b61734027e3b8077` |
| Tree nguồn | `10cb8ffba44fe81c9a1b8040008a77ff4b03660a` |
| Nhánh hồ sơ riêng | `sim-to-real/implementation` |

Đọc `git rev-parse HEAD` tại checkout đúng phiên bản để lấy SHA snapshot. Kết quả audit và giao Git được báo riêng sau khi đóng băng tree. Hồ sơ này không tự xác nhận audit, push hay nghiệm thu.

## Việc cần quyết định

- Owner đã duyệt phương án A, S2R-P1 giới hạn cho AUTO-01, chỉ hồ sơ offline và giao Git sau audit. Quyền kết thúc cùng lượt. Xem [Quyết định](S2R_DECISIONS.md).
- Bước kế tiếp đề xuất xin quyền AUTO-02 cho bốn GAP nhóm A. Còn thiếu liên kết consumer, cấu hình Step07, nguồn chuẩn độc lập và sổ attempt. Không sửa B2.3 hoặc thay đổi tiêu chí của V2. Xem [Bàn giao V2](S2R_WORKSPACE_HANDOFF.md).
- Chặn phần cứng do CURRENT_MCU_IDENTITY_UNVERIFIED, ngoại lệ watchdog, chưa chứng minh gate độc lập, ngắt điện hai driver và cách ly nguồn cho phép đo thụ động. Bản duyệt phần cứng vẫn DRAFT, motor_enable_allowed=false. ACTIVE_CONFIGURATION_UNKNOWN.

## Mức bao phủ

- [Danh mục GAP](S2R_GAP_REGISTER.md) có 38 OPEN, 0 đóng. A/B/C/D/E/F lần lượt 4/2/3/4/4/21. S2R dẫn 17, V2 đối soát 21. P0/P1/P2/P3 lần lượt 15/18/4/1.
- [Ma trận M01–M12](S2R_MEASUREMENTS.md) có 12 PENDING, 0/12 được công nhận VALID.
- [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json) ghi bốn CFG khớp SHA-256 bản sao và archive, cùng giới hạn sử dụng lịch sử.
- [Chỉ mục bằng chứng](../../artifacts/sim_to_real/evidence_index/evidence_index_v1.json) có 18 nhóm. 16 nhóm được kiểm trực tiếp ở mức ghi trong chỉ mục, gồm 2/7 cặp map được báo ở EV-015. EV-008 và EV-009 chỉ kế thừa. Ba BIN KIN2 nằm trong 35 BIN. Có thêm 20 CSV và 20 TXT.
- [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json) gồm FK, scale, envelope, chuỗi thời gian và thống kê KIN2. Bản trial17 ngắn bị loại. Chưa có chuẩn chuyển động ngoài đồng bộ.

## Các gói

| Gói | Trạng thái | Phạm vi |
| --- | --- | --- |
| AUTO-00 | PARTIAL đã tiếp nhận | Kiểm kê chỉ đọc |
| AUTO-01 | Candidate | Hồ sơ và tính lại offline |
| AUTO-02 | Chưa duyệt | Đề xuất corrective offline DP-01 |
| AUTO-03 | Chưa duyệt | Đề xuất kiểm cảm biến và TF thụ động |
| AUTO-04 | Chưa duyệt | Đề xuất định danh firmware riêng |
| AUTO-05 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-06 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-07 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-08 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-09 | Chưa duyệt | Chưa chốt phạm vi |
