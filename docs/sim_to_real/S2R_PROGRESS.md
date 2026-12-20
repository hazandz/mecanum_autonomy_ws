# S2R · Tiến độ chuyển giao từ mô phỏng sang robot thật

## INT-KIN-01 · INTEGRATED_PASS_OFFLINE

2026-12-20T13:27:00+07:00 · ICT · [Commit tích hợp da3eea71477c463add20227cfaad63fe122b737c](https://github.com/hazandz/mecanum_autonomy_ws/commit/da3eea71477c463add20227cfaad63fe122b737c) · Tree `fa92dab6603c9e3c033fab2beb15c220d3f00f4a`

Ngày 20/12/2026, Workspace S2R đã đối chiếu GitHub, kiểm chứng độc lập và tiếp nhận INT-KIN-01. CLI 2 đã xác minh lại hai nhánh `s2r-auto-02-int-kin-01` và `integration/implementation` cùng trỏ tới commit trên. Integration đã fast-forward một commit từ parent duy nhất `3fbfb42acd79d0ab1a14f407b61734027e3b8077`. Chỉ emulator và test KIN giống từng byte với R2. Năm tệp ngoài KIN giữ nguyên bản integration trước đó. R2 đầy đủ vẫn ở nhánh riêng.

**Kết quả do CLI 2 báo cáo trong INT-KIN-01** · Thực thi và kiểm chứng trong 350,255 giây. Gói tracking này chỉ đối chiếu tĩnh.

| Phạm vi | Kết quả |
| --- | --- |
| Baseline trước tích hợp | 80/80 |
| Candidate và sau tích hợp | KIN 94/94 · LiDAR 23/23 · Reference 11/11 · Evaluation 17/17 |
| Hồi quy và kiểm tra biên ingress riêng ở cả hai mốc | 145/145 và 3/3 |
| K-DUP và hai phép kiểm trên cùng 480 chuỗi | 10/10 · Matrix A 480/480 · Matrix B 480/480 |
| Kiểm toán source độc lập | 25/25 `PASS_OFFLINE` |

Bản tích hợp riêng KIN có 145 test, giữ đủ 80 node ID ban đầu. Bản R2 đủ bảy tệp có 163 test. Không ghi nhận mất test do lỗi collection.

`F01_STATUS=INTEGRATED_OFFLINE` · `GAP_KIN_001=OPEN` · `AUTO_02_OVERALL=PARTIALLY_INTEGRATED_OFFLINE` · `CANONICAL_TRANSITION=NONE`

Đề xuất [đối soát với V2](S2R_WORKSPACE_HANDOFF.md) về Step07, quy tắc LiDAR và metadata trên đường truyền, chuẩn hóa reference, F13 và quản trị đánh giá trước benchmark chính thức. Các bước này chưa được duyệt triển khai.

Các mục R2 và R1 bên dưới ghi trạng thái tại thời điểm bàn giao từng candidate, trước INT-KIN-01.

## R2 · S2R-02-F01 · IMPLEMENTED_OFFLINE_ONLY

2026-12-20T12:37:57+07:00 · ICT · Source [a3bfa8fb7a5e88950be6b866a460fafd6bb1a337](https://github.com/hazandz/mecanum_autonomy_ws/commit/a3bfa8fb7a5e88950be6b866a460fafd6bb1a337) · Tree kiểm toán `c051f19a7e7eb4556c22c4f0917f58980abc967c`

Workspace S2R đã tiếp nhận DP-02 `PASS_OFFLINE` cho kiểm chứng và đánh giá R1 `REVISE`. Theo [quyết định của Owner](S2R_DECISIONS.md) ngày 20/12/2026, R2 chỉ sửa nhận diện timestamp bánh xe trùng sau khi mất mốc tích phân. Đã xác minh SHA trên GitHub ở nhánh `s2r-auto-02-kin-f01-corrective-r2`, parent duy nhất `3fbfb42acd79d0ab1a14f407b61734027e3b8077`. Audit source độc lập `PASS_OFFLINE` cho F01. Dùng 0/2 vòng sửa bổ sung.

| Kiểm tra | R1 tái lập | R2 |
| --- | --- | --- |
| Bốn tệp pytest | 107/107 | 163/163, giữ đủ 107 ID cũ |
| K-DUP-01…10 | 4/10 | 10/10 |
| Phục hồi U/V | 240/480 | 480/480 |
| Từng duplicate và phục hồi trên cùng 480 chuỗi | 8/480 | 480/480 |

R2 phát hiện đủ 5 mutant. Chưa merge, chưa nghiệm thu toàn AUTO-02, chưa kiểm runtime. Cần [đối soát với V2](S2R_WORKSPACE_HANDOFF.md) về các lượt Step07 dùng raw odometry, LiDAR, nguồn reference, model và đăng ký đánh giá. Giữ 38 GAP OPEN và 12 nhóm đo PENDING. AUTO-03 chưa được duyệt.

## Lịch sử đến R1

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
| AUTO-02 | PARTIALLY_INTEGRATED_OFFLINE | Đã tích hợp hai tệp KIN. LiDAR, Reference và Evaluation của R2 vẫn ở nhánh riêng. |
| AUTO-03 | Chưa duyệt | Đề xuất kiểm cảm biến và TF thụ động |
| AUTO-04 | Chưa duyệt | Đề xuất định danh firmware riêng |
| AUTO-05 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-06 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-07 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-08 | Chưa duyệt | Chưa chốt phạm vi |
| AUTO-09 | Chưa duyệt | Chưa chốt phạm vi |
