# S2R · Tiến độ chuyển giao từ mô phỏng sang robot thật

**2026-12-20T00:22:12+07:00 · ICT · S2R-AUTO-02 · IMPLEMENTED_OFFLINE_ONLY**

Mục tiêu là so sánh PPO hoặc Hybrid với Nav2 DWB trên cùng điều kiện kiểm chứng. Sau AUTO-00 PARTIAL, Workspace S2R đã tiếp nhận AUTO-01 PASS_OFFLINE tại `89fb270b6505949c28f9964c0191920ec5d5f9a1` (hồ sơ ngày 19/12/2026, GitHub đã đối chiếu). Mốc integration dưới đây giữ nguyên.

| Mốc | Định danh |
| --- | --- |
| Nguồn | `integration/implementation` |
| Commit nguồn | `3fbfb42acd79d0ab1a14f407b61734027e3b8077` |
| Tree nguồn | `10cb8ffba44fe81c9a1b8040008a77ff4b03660a` |
| Nhánh hồ sơ riêng | `sim-to-real/implementation` |

## Candidate AUTO-02

Nhánh `s2r-auto-02-offline-gap-corrective-r1` đã được đối chiếu trên GitHub. Source `ad348a3174a2cab6189bcfce4360f1e590e67585` · tree `ed918972ddbd578fe094e99c286f78967ee6ff60` · audit độc lập `PASS_OFFLINE` · 107/107 ca trên bốn tệp test. Baseline đạt 80/80. Candidate đạt 38 ca KIN, 30 ca LiDAR, 14 ca reference và 25 ca đánh giá sau hai vòng sửa biên mở. Kết quả chỉ áp dụng cho kiểm tra offline.

Source có parent trực tiếp là commit integration ở trên. Nhánh hồ sơ chỉ ghi nhận kết quả. Chưa merge, chưa có nghiệm thu AUTO-02 của Owner. Dùng `git rev-parse HEAD` trên bản checkout hồ sơ để xác định snapshot khi bàn giao.

## Việc cần quyết định

- Owner đã duyệt phương án A, S2R-P1 giới hạn cho AUTO-02. Quyền dừng khi kết thúc lượt. Xem [Quyết định](S2R_DECISIONS.md).
- Đề xuất V2 chốt DP-02 về metadata LiDAR và nguồn tham chiếu. Còn thiếu liên kết consumer, nguồn Step07, định danh model và sổ attempt. Giữ nguyên B2.3. Xem [Bàn giao V2](S2R_WORKSPACE_HANDOFF.md).
- Chặn phần cứng do CURRENT_MCU_IDENTITY_UNVERIFIED, ngoại lệ watchdog, chưa chứng minh gate độc lập, ngắt điện hai driver và cách ly nguồn cho phép đo thụ động. Bản duyệt phần cứng vẫn DRAFT, motor_enable_allowed=false. ACTIVE_CONFIGURATION_UNKNOWN. INDEPENDENT_DRIVE_ISOLATION_UNVERIFIED, HARDWARE_GATE_UNVERIFIED và MOTOR_ENABLE_NOT_APPROVED. AUTO-03 cần quyền riêng và bằng chứng cách ly dẫn động, kiểm tra backfeed và duy trì nguồn cảm biến.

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
| AUTO-01 | PASS_OFFLINE đã tiếp nhận | Hồ sơ và tính lại offline, đã xác minh GitHub |
| AUTO-02 | IMPLEMENTED_OFFLINE_ONLY | Source riêng đã push, chờ Owner xem xét |
| AUTO-03 | Chưa duyệt | Đề xuất kiểm cảm biến và TF thụ động |
| AUTO-04 | Chưa duyệt | Đề xuất định danh firmware riêng |
| AUTO-05 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-06 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-07 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-08 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-09 | Chưa duyệt | Chưa chốt phạm vi |
