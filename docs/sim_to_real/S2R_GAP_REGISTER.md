# Danh mục 38 GAP

[Tiến độ](S2R_PROGRESS.md) · [Phép đo](S2R_MEASUREMENTS.md) · [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json) · [Chỉ mục bằng chứng](../../artifacts/sim_to_real/evidence_index/evidence_index_v1.json)

## Danh sách chính

Nguồn chung của từng dòng là bảng Gap do Workspace trích từ ROS2_NAV2_DRL_Gap_Register_2026-12-15.xlsx và phân công bàn giao 19/12/2026. Trạng thái OPEN phản ánh checkpoint bàn giao. Không suy ra trạng thái hiện hành của B2.3. P0–P3 là ưu tiên vấn đề, độc lập với quyền thực hiện.

17 GAP nhóm A–E do S2R dẫn dắt. 21 GAP nhóm F do V2 đối soát, S2R phối hợp. Phân bố P0/P1/P2/P3 là 15/18/4/1. Phân bố A/B/C/D/E/F là 4/2/3/4/4/21.

| ID | Ưu tiên | Nhóm | Đầu mối | Canonical | Mốc sớm | Phụ thuộc | Vấn đề gốc | Điều kiện đề xuất gốc |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GAP-KIN-001 | P0 | A | S2R | OPEN | sim_eval | Phiên bản plugin | Sai hệ số yaw | Đúng FK/IK và đánh giá lại kết quả phụ thuộc. |
| GAP-OBS-002 | P1 | A | S2R | OPEN | B4 | LIDAR-002 | Hai cách xử lý no-return | Mọi khác biệt có lý do, không biến vùng mù thành tự do. |
| GAP-OBS-001 | P1 | A | S2R | OPEN | B4 | PPO-003 | Hai thang đo khoảng cách | Feature cùng nghĩa trên luồng policy, không tái dùng sai observer. |
| GAP-EVAL-001 | P2 | A | S2R | OPEN | B4 | Pilot, B7 | Thiếu khóa benchmark | Mỗi attempt có trạng thái và không rò test. |
| GAP-GEO-001 | P1 | B | S2R | OPEN | B4 | M09 | Ba mô hình hình học | Mọi sai lệch có lý do, không cộng lặp margin. |
| GAP-GEO-002 | P2 | B | S2R | OPEN | B4 | GEO-001 | Khối lượng, quán tính và visual | Khớp mô hình được duyệt, không dùng visual thay collision. |
| GAP-LIDAR-001 | P0 | C | S2R | OPEN | SLAM | M09/12 | Phản chiếu trái phải | Không phản chiếu ở bất kỳ tầng nào. |
| GAP-LIDAR-002 | P1 | C | S2R | OPEN | B4 | M04/09/12 | Khác luật scan | Đạt cận phát hiện, sai số và độ phủ đã duyệt. |
| GAP-TIME-001 | P0 | C | S2R | OPEN | Trước EKF thật | M02/12 | Thời gian không đồng nhất | Không lấy mẫu tương lai hoặc nối epoch. |
| GAP-SAFE-003 | P0 | D | S2R | OPEN | Trước động cơ | M08, firmware chuẩn | Ngoại lệ bench | Mất lệnh dừng và không tự khởi động lại. |
| GAP-SAFE-004 | P0 | D | S2R | OPEN | Trước có tải | M08/10 | Bảo vệ bám và công suất | Đúng điều kiện làm việc, lỗi đưa về trạng thái đã duyệt. |
| GAP-KIN-002 | P0 | D | S2R | OPEN | Trước odom thật | M08, KIN2 | CPR và dấu | Dấu đúng, sai số trong cận được duyệt. |
| GAP-PHY-002 | P1 | D | S2R | OPEN | B4 | KIN-002, M01/06/10 | Vượt khả năng feedforward | Cả hai controller chạy cùng miền đã đo. |
| GAP-LOC-001 | P0 | E | S2R | OPEN | SLAM | KIN-002, LIDAR-001, TIME-001 | Xoay chồng bản đồ | Một chủ mỗi TF, residual theo cận, map lặp lại. |
| GAP-LOC-002 | P1 | E | S2R | OPEN | B6 | LOC-001 cho real | Map và AMCL | Map đúng profile được duyệt, healthy và chính xác. |
| GAP-PHY-001 | P1 | E | S2R | OPEN | B4 | M01/02/03/06/10 | Điều khiển trực tiếp thân | Cận dự báo đạt mức duyệt trên dữ liệu ngoài fit. |
| GAP-PHY-003 | P3 | E | S2R | OPEN | Sau baseline | PHY-001 | Chưa biết lợi ích mô phỏng con lăn | Chỉ chọn nếu lợi ích xác minh được. |
| GAP-B23-001 | P0 | F | V2 | OPEN | M2 | B2.2 | R08 loại tick giữ | Không đếm đôi, không giữ qua lỗi hoặc reset. |
| GAP-B23-002 | P0 | F | V2 | OPEN | M2 | B23-001 | Cắt chuyển động trước action | Liên tục trong đoạn, zero đúng chỗ, không lệnh cũ. |
| GAP-B23-003 | P0 | F | V2 | OPEN | M2 | M1 giới hạn | Định danh và kết thúc | Cùng verdict khi replay, không nhận nhầm ACK. |
| GAP-B23-004 | P0 | F | V2 | OPEN | B2.3 | B23-001…003, CTRL-001 | Thiếu nghiệm thu candidate | 29 verdict đạt đúng nghĩa, R08 một lượt 30/1000 và 6 nhóm. |
| GAP-CTRL-001 | P0 | F | V2 | OPEN | M2 | LC07–08, audit S2a | Không giữ được miền V/A/J | Không rỗng trong miền tuyên bố, đạt đáp ứng đã duyệt. |
| GAP-CTRL-002 | P0 | F | V2 | OPEN | B4 | CTRL-001 | Hai đường Safety khác nhau | Sai khác chỉ theo contract được duyệt. |
| GAP-SAFE-001 | P0 | F | V2 | OPEN | B2.3 | B23-001 | Hạn lệnh qua Final | Không giữ quá hạn, không dùng receipt thay ACK. |
| GAP-SAFE-002 | P1 | F | V2 | OPEN | B4 | M02/03/09 | Vùng cấm quanh mọi hướng | Bảo vệ mọi hướng và còn đường khả thi trong tập đã khóa. |
| GAP-NAV-001 | P1 | F | V2 | OPEN | B6 | KIN-001, LOC-002, CTRL-002 | Thiếu baseline tương đương | Baseline đạt phạm vi yêu cầu với cùng guard. |
| GAP-PPO-001 | P1 | F | V2 | OPEN | B3 | B23-004 | Chưa chứng minh Gym và PPO | Gym đúng trước update, load lại nhất quán. |
| GAP-PPO-002 | P1 | F | V2 | OPEN | B3 | B2.3, OBS | Twist nhiễu vượt scale | Không che quá tốc hoặc bỏ mẫu có thiên lệch. |
| GAP-PPO-003 | P1 | F | V2 | OPEN | B4 | B3, NAV-001 cho replay | Goal cố định sang đường động | Đạt tiêu chí chuyển giao được duyệt trên tập validation. |
| GAP-PPO-004 | P1 | F | V2 | OPEN | B4 | SAFE-002, CTRL-001 | Reward và quyền action | Không chọn checkpoint chỉ theo return, loại đường tắt. |
| GAP-PPO-005 | P2 | F | V2 | OPEN | B4 | M02/06 | Trạng thái ẩn | Có căn cứ giữ hoặc đổi schema trước train dài. |
| GAP-DR-001 | P1 | F | V2 | OPEN | B4 | PHY-001, LIDAR-002 | Thiếu phân phối đo | Measured chỉ từ VALID, không rò final. |
| GAP-PERF-001 | P1 | F | V2 | OPEN | B3 | B23-004 | Không có tốc độ hữu ích | Ngân sách chứng minh được cho ba seed. |
| GAP-HYB-001 | P1 | F | V2 | OPEN | B6 | B5, NAV-001 | Hybrid chưa khép | Không phát lệnh từ path cũ, settle đúng mission. |
| GAP-HYB-002 | P1 | F | V2 | OPEN | B6 | CTRL-002, HYB-001 | Safety và Final chưa nhận Hybrid | Mode mới chạy được qua Safety, mode sai bị từ chối. |
| GAP-PI-001 | P1 | F | V2 | OPEN | Trước HIL | B3 mẫu, B5 model | Chưa đo Pi tải đầy | Đạt hạn, không đổi quyết định tại biên Safety. |
| GAP-HIL-001 | P0 | F | V2 | OPEN | Trước deploy_real | SAFE-003/004, PI-001 | HIL chưa đại diện production | Không TBD, đủ Gate và phê duyệt riêng. |
| GAP-OPS-001 | P2 | F | V2 | OPEN | B2.3 | M1 | Runner nhiều vai trò | Không đổi nghĩa, giảm overhead có đo. |

Fingerprint SHA-256 của ID, ưu tiên và nhóm theo thứ tự ASCII với LF cuối là `72775f455eabc74d853b92d53f7fbfeb51d0d04f994560bb3352bd7b0d7b984a`.

Các mã ngắn trong phụ thuộc và bảng tiếp theo dùng tiền tố GAP- ngầm định. M09/12 là M09 và M12. B23-001…003 là ba ID liên tiếp. SAFE-003/004 là hai ID. M1, M2, B*, LC07–08, S2a, Pilot, OBS, KIN2, plugin và firmware là phụ thuộc ngoài danh mục phép đo. Dấu gạch ngang là chưa gán phép đo trực tiếp.

## Theo dõi kỹ thuật

Bốn dòng nhóm A dưới đây cùng trỏ tới candidate AUTO-02. Source `ad348a3174a2cab6189bcfce4360f1e590e67585` · tree `ed918972ddbd578fe094e99c286f78967ee6ff60` · audit độc lập `PASS_OFFLINE` · 107/107 ca trên bốn tệp test. Chưa tích hợp hoặc nghiệm thu GAP. Các nhóm khác giữ nguyên checkpoint AUTO-01, chưa ghi candidate hoặc verdict. Cột cuối ghi việc còn thiếu ưu tiên thực hiện trước. Nguồn EV-xxx là S2R-EV-xxx. Tên trường tiếng Anh trỏ tới [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json). CFG trỏ tới [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json). V2 là yêu cầu đối soát, chưa kiểm tra lane B2.3.

| Mã ngắn | Kỹ thuật | Bằng chứng và nguồn | Phép đo liên quan | Việc tiếp theo |
| --- | --- | --- | --- | --- |
| KIN-001 | Sửa offline, 38/38 | DP-01.1 · K-1 sau NaN và rollback. Tách mốc tin cậy, bỏ mẫu rollback, đặt baseline mới rồi mới tích phân | M06 M09 M12 | Cùng V2 truy cấu hình Step07 và lượt thực sự dùng raw odom. |
| OBS-002 | Sửa offline, 30/30 | DP-01.2 · L-1 đến L-3. Bác MEASURED khi các mốc dẫn tới sector khác nhau. Giữ FULL_TURN, kiểm float32 và no_return | M04 M12 | V2 chốt DP-02 cho hình học đường truyền, N111 và các consumer trước khi gắn X3. |
| OBS-001 | Chỉ bổ sung test, 14/14 | DP-01.3 · O-1 và O-2. Oracle mét độc lập, LOCAL /10 và Research /5, signed zero và 324 byte | M04 M09 | Cùng V2 chốt nguồn mét, model, normalizer và scale Hybrid theo DP-02/03. |
| EVAL-001 | Sửa offline, 25/25 | DP-01.4 · E-1 và E-2. Kiểm ba seed trở lên và cùng tập ô trước khi đọc. Kiểm primary, retry, mẫu số và CI | — | Cần V2 và Owner chốt nguồn duyệt, clock và sổ lượt độc lập để kiểm thiếu lượt. |
| GEO-001 | Đã so mô hình | geometry, CFG-01 | M09 | Chốt datum, tách footprint khỏi bao vật lý và padding. |
| GEO-002 | Đã so mô hình | geometry, EV-018 | M09 | Xác minh link cảm biến, cân xe và đo tâm khối. |
| LIDAR-001 | Thiếu chuẩn vật lý | CFG-03/04, EV-005 | M04 M09 M12 | So dấu y vật chuẩn từ tia đến bản đồ. |
| LIDAR-002 | Thiếu chuẩn vật lý | EV-001/005, lidar | M04 M09 M12 | Thu toàn bộ ranges với chuẩn khoảng cách. |
| TIME-001 | Thiếu chuẩn vật lý | EV-016, timing | M02 M12 | Lập bảng clock, epoch và marker đồng thời. |
| SAFE-003 | Chờ kiểm phần cứng | CFG-01, EV-017, safety | M07 M08 M11 | Chứng minh gate độc lập, xác minh ảnh nạp và expiry. |
| SAFE-004 | Chờ kiểm phần cứng | safety, EV-011 | M06 M08 M10 | Tách diagnostic bench, kiểm rating và bảo vệ tải. |
| KIN-002 | Chờ kiểm phần cứng | EV-010/014 | M06 M08 M09 | Đo từng bánh nhiều vòng, phân biệt dấu motor và encoder. |
| PHY-002 | Chờ kiểm phần cứng | envelope, EV-011 | M01 M06 M10 | Đối chiếu tám góc và miền bám chung với V2. |
| LOC-001 | Chưa có đối chứng | EV-005/015, CFG-02 | M04 M05 M06 M12 | Kiểm chủ TF, sau đó so góc ngoài khi quay có phép. |
| LOC-002 | Chưa có đối chứng | EV-015 | M05 M12 | Gắn map hash với profile và chuẩn pose ngoài. |
| PHY-001 | Chưa có đối chứng | EV-010/012 | M01 M02 M03 M06 M10 | Tách fit và kiểm ngoài fit, đo trượt thân. |
| PHY-003 | Chưa có đối chứng | Chưa có đối chứng | M01 M06 | So residual sau baseline cùng dữ liệu. |
| B23-001 | Chờ V2 đối soát | V2 | M11 | Đối soát trace giữ và reset. |
| B23-002 | Chờ V2 đối soát | V2 | M02 M11 | Đối soát biên action. |
| B23-003 | Chờ V2 đối soát | V2 | M11 | Truy định danh ACK từng epoch. |
| B23-004 | Chờ V2 đối soát | V2 | — | Đối chiếu sổ nghiệm thu của V2. |
| CTRL-001 | Chờ V2 đối soát | V2 | M01 M06 | So ràng buộc với miền bám. |
| CTRL-002 | Chờ V2 đối soát | V2 | M02 M03 | So contract từng mode. |
| SAFE-001 | Chờ V2 đối soát | V2 | M02 M11 | Đối chiếu mốc hết hạn và ACK. |
| SAFE-002 | Chờ V2 đối soát | V2 | M02 M03 M09 | Đối chiếu vùng quét, tránh cộng lặp trễ. |
| NAV-001 | Chờ V2 đối soát | V2 | M05 M06 | Đối chiếu guard DWB. |
| PPO-001 | Chờ V2 đối soát | V2 | — | Đối chiếu bằng chứng load lại. |
| PPO-002 | Chờ V2 đối soát | V2 | M01 M02 | Kiểm phạm vi twist và mẫu bị bỏ. |
| PPO-003 | Chờ V2 đối soát | V2 | M05 | Đối soát tập validation và replay. |
| PPO-004 | Chờ V2 đối soát | V2 | M01 M03 | Kiểm tiêu chí chọn checkpoint. |
| PPO-005 | Chờ V2 đối soát | V2 | M02 M06 | So ảnh hưởng độ trễ và bám. |
| DR-001 | Chờ V2 đối soát | V2 | M01 M04 M06 M10 | Tách tập đo và final trước fit. |
| PERF-001 | Chờ V2 đối soát | V2 | — | Đối soát ngân sách ba seed. |
| HYB-001 | Chờ V2 đối soát | V2 | M05 M11 | Đối chiếu epoch và settle. |
| HYB-002 | Chờ V2 đối soát | V2 | M02 M03 | So ma trận mode và guard. |
| PI-001 | Chờ V2 đối soát | V2, EV-016 | M02 M10 M12 | Xác định tải và marker inference. |
| HIL-001 | Chờ V2 đối soát | V2, EV-017 | M07 M08 M10 M11 | Đối chiếu firmware thực và các Gate. |
| OPS-001 | Chờ V2 đối soát | V2 | M02 | So overhead và nghĩa verdict. |

## DP-01 tại integration

Tại AUTO-01, đã đọc source và định nghĩa test ở `3fbfb42acd79d0ab1a14f407b61734027e3b8077`, chưa chạy test dự án trong gói đó. Đường dẫn tính từ gốc repository. Trường dp01 lưu hash và Git blob của integration trước corrective.

| Nguồn | GAP ngắn | Source | Test |
| --- | --- | --- | --- |
| DP-01.1 | KIN-001 | `ros2_ws/src/mecanum_base_bridge/mecanum_base_bridge/sim_eval_wheel_odometry_emulator.py` | `ros2_ws/src/mecanum_base_bridge/test/test_sim_eval_wheel_odometry_emulator.py` |
| DP-01.2 | OBS-002 | `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/observations/lidar_ray_classification.py` | `ros2_ws/src/mecanum_nav_rl/test/test_lidar_ray_classification.py` |
| DP-01.3 | OBS-001 | `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/observations/policy_reference_features.py` | `ros2_ws/src/mecanum_nav_rl/test/test_policy_reference_features.py` |
| DP-01.4 | EVAL-001 | `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/core/evaluation_attempts.py` | `ros2_ws/src/mecanum_nav_rl/test/test_evaluation_attempts.py` |

## Theo dõi kỹ thuật sau DP-02 và R2

2026-12-20T12:37:57+07:00 · ICT · Source [a3bfa8fb7a5e88950be6b866a460fafd6bb1a337](https://github.com/hazandz/mecanum_autonomy_ws/commit/a3bfa8fb7a5e88950be6b866a460fafd6bb1a337) · Tree kiểm toán `c051f19a7e7eb4556c22c4f0917f58980abc967c`

Workspace S2R tiếp nhận DP-02. Owner chỉ duyệt sửa F01 trong R2. Các dòng sau bổ sung thông tin kỹ thuật, giữ nguyên danh sách chính và trạng thái OPEN.

| Mã ngắn | Bằng chứng | Còn chờ |
| --- | --- | --- |
| KIN-001 | S2R-02-F01 dùng mốc tin cậy để bác timestamp trùng. 94/94 test KIN, 10/10 chuỗi K-DUP, 480/480 cho cả hai phép kiểm. Audit độc lập PASS_OFFLINE. | Chưa kiểm runtime. V2 xác định lượt Step07 phụ thuộc raw odometry và cấu hình ingress đã cài. |
| OBS-002 | DP-02 ghi nhận F02 ở N193, N169 và biên mở N111. R2 giữ nguyên LiDAR của R1. | Chốt tâm tia, biên sector, đảo chiều, ánh xạ float32 của B2 và cách đánh giá sức khỏe scan. |
| OBS-001 | LOCAL /10, Research /5 và Gate B dùng nguồn điểm khác nhau. | Xác minh claim nguồn, đơn vị, transform, model, normalizer và chuẩn hóa trước khi dùng cho policy. |
| EVAL-001 | Kiểm plan trước khi duyệt lượt trong module offline. | Cần nguồn phê duyệt độc lập, miền đồng hồ và sổ lượt để đối chiếu tính đầy đủ. |

## Theo dõi kỹ thuật sau INT-KIN-01

2026-12-20T13:27:00+07:00 · ICT · [Integration da3eea71477c463add20227cfaad63fe122b737c](https://github.com/hazandz/mecanum_autonomy_ws/commit/da3eea71477c463add20227cfaad63fe122b737c) · Tree `fa92dab6603c9e3c033fab2beb15c220d3f00f4a`

Cả bốn GAP nhóm A vẫn OPEN. Chỉ hai tệp KIN đã vào integration. Năm tệp khác của R2 vẫn ở nhánh riêng.

| GAP hiện có | Kết quả offline và phần còn mở |
| --- | --- |
| GAP-KIN-001 | F01 đã tích hợp offline. Mốc thời gian tin cậy giúp bác duplicate cả sau khi mất interval. Lỗi thông thường giữ pose, rollback vẫn được xét trước payload. INT-KIN-01 báo cáo 145/145 test, Matrix A và B đều 480/480. Chưa xác minh bản cài runtime và đầy đủ kết quả Step07 phụ thuộc. |
| GAP-OBS-002 | LiDAR giữ nguyên source trước INT-KIN-01. F02, N111, N169, N193, metadata float32, biên sector, đảo chiều và sức khỏe scan còn chờ contract. Không đổi consumer policy hoặc Safety. |
| GAP-OBS-001 | Cần xác minh nguồn reference, liên kết model, scale và normalizer. F13 chỉ bàn giao V2, chưa sửa Gate B. |
| GAP-EVAL-001 | Chưa tích hợp corrective Evaluation của R2. Cần nguồn phê duyệt, clock domain và sổ attempt độc lập. Chưa đủ căn cứ công nhận sẵn sàng benchmark. |
