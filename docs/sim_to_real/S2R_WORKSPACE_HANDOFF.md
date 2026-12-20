# Bàn giao kỹ thuật cho Workspace V2

[Tiến độ](S2R_PROGRESS.md) · [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json) · [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json) · [Chỉ mục bằng chứng](../../artifacts/sim_to_real/evidence_index/evidence_index_v1.json)

Mốc so sánh là integration `3fbfb42acd79d0ab1a14f407b61734027e3b8077`, manual `148fe4c4d812ee05670a15e2ed89348f5d3a86e5` và WP12 `476d114697f5f3fb034dddd48c82d9297c3888b7`. DP-01 trỏ tới cặp source và test trong [danh mục GAP](S2R_GAP_REGISTER.md). Các lựa chọn dưới đây chờ phối hợp, không thay model, contract, Gate hoặc trạng thái B2.3.

## Đối chiếu với V2 và candidate nhóm A

Source `ad348a3174a2cab6189bcfce4360f1e590e67585` · tree `ed918972ddbd578fe094e99c286f78967ee6ff60` · audit độc lập `PASS_OFFLINE` · 107/107 ca trên bốn tệp test. Nhánh `s2r-auto-02-offline-gap-corrective-r1` chưa tích hợp. Các tác động dưới đây cần đối soát trước khi dùng. Không tự đồng bộ sang B2.3.

**MEDIUM · DP-02.** Với biên mở, 111 tia, góc đầu −3.1109304640277307 rad, bước 0.05660427303765393 rad, góc đầu ngược 3.115539570114202 rad, hai tâm suy ra lệch khoảng 2,50 × 10⁻¹⁶ rad dù phép tính binary64 tuần tự đảo được. Khi tia số 1 là 0,2 m và các tia khác 4 m, xuôi bị bác vì mơ hồ, ngược nhận ở sector 1. Cần quy định cách diễn giải metadata, không mặc định hai hình học này tương đương. Chưa xác minh cách truyền của X3 hoặc Gazebo.

| GAP | Nguồn và giới hạn quan sát | Hệ quả có thể có | V2 cùng quyết định | S2R làm độc lập khi được duyệt |
| --- | --- | --- | --- | --- |
| GAP-GEO-001 | CFG-01 và B2 SDF, track 190 và 222,18 mm, K 203 và 219,09 mm | Cùng tốc độ bánh, yaw B2 thấp hơn 7,34% | Datum và margin | Đo M09 và so FK |
| GAP-GEO-002 | Owner 2 kg, B2 khai báo 2,6 kg, Xacro 2,95 kg có link camera | Đáp ứng và quán tính có thể lệch | Tải tham chiếu | Tách khối lượng theo link |
| GAP-LIDAR-001, GAP-LIDAR-002, GAP-TIME-001 | CFG-03/04, EV-001/005/016. Mẫu cuối 340 phần tử, nhận khoảng 11,70–11,76 Hz, tuổi stamp khoảng 86 ms. B2 500/10 Hz, Gazebo Xacro 500/6 Hz | Thay đổi phân bố feature và độ mới | Chính sách resample và clock | Đo hướng và từng tia, tách acquisition khỏi receive |
| GAP-LOC-001 | CFG-02 và sim_eval EKF. Wheel cùng vx, vy, manual thêm wz. IMU cùng wz, sim thêm yaw | Khác nguồn heading và tương quan | Chọn reference yaw và chủ TF từng mode | Đối chiếu timing và residual, chưa kết luận lỗi fusion |
| GAP-KIN-002 | EV-010/014, 937,2 danh định và khoảng 906 một bánh | Cùng count, dùng 906 tăng scale 3,44% | Chọn nguồn scale sau đo | Xác minh dấu và đo nhiều vòng |
| GAP-PHY-002 | system_contracts.yaml và profile manual. Đỉnh lý tưởng 1883,41 counts/s dưới trần 2000, FF 450,57–475,91 vượt 400 permille. KIN2 chỉ 1400 | Có thể bão hòa dù action trong hộp | Miền đo chung PPO/DWB | So từng góc với FF rồi chuẩn bị M01/M06 |
| GAP-SAFE-003, GAP-SAFE-004 | Manual bench bỏ expiry, tracking có ngoại lệ. Owner xác nhận hai STBY chung PB10 và công tắc ngắt tổng. CFG-01 yêu cầu PB10 cấp tín hiệu cho gate và E-stop thường đóng ép STBY thấp. Chưa chứng minh gate độc lập hoặc đo ngắt điện | Chưa thể suy safe stop hoặc chuyển ngoại lệ sang HIL | Ranh giới bench và production | Đối chiếu firmware, gate và M08 |
| GAP-KIN-001 | K-1 · Sau lỗi, mốc tin cậy còn để phát hiện rollback. Ba mẫu phiên mới cho x bằng 0, 0 và 0,01 m | Đổi thời điểm có raw odom. EKF sim chỉ chọn vx và vy từ bánh | Xác định cấu hình và kết quả Step07 cần đối soát | Xác định phiên bản đã cài và lượt dùng raw odom |
| GAP-OBS-002 | L-1 đến L-3 · Bác xung đột sector MEASURED. FULL_TURN giữ nguyên. Safety, Research và lidar.py còn logic riêng | Toàn +Inf và vùng mù có thể được xử lý khác nhau | DP-02 về float32, đầu mút, chiều quét và ràng buộc consumer | Mở rộng đối chứng từ metadata được phép đọc |
| GAP-OBS-001 | O-1/O-2 · Chỉ thêm test. Cùng khai sai scale vẫn có thể qua kiểm tra. Dấu zero thay một byte trong ví dụ 81D | Có thể trộn LOCAL /10 và Research /5 hoặc chia hai lần | Chốt nguồn điểm mét, model, normalizer và Hybrid trước binding | Đối chiếu schema và snapshot tổng hợp |
| GAP-EVAL-001 | E-1/E-2 · Bác thiếu seed hoặc khác tập ô trước khi duyệt lượt. Không chứng minh đủ lượt bằng thống kê trên tập con | Có thể lệch so sánh PPO/DWB nếu thiếu lượt lỗi | Xác định nguồn phê duyệt, clock và sổ attempt độc lập | Kiểm thêm missingness và retry bằng dữ liệu tổng hợp |

## Bàn giao V2 sau DP-02 và R2

2026-12-20T12:37:57+07:00 · ICT · Source [a3bfa8fb7a5e88950be6b866a460fafd6bb1a337](https://github.com/hazandz/mecanum_autonomy_ws/commit/a3bfa8fb7a5e88950be6b866a460fafd6bb1a337) · Tree kiểm toán `c051f19a7e7eb4556c22c4f0917f58980abc967c`

**R2 đã kiểm offline theo quyền Owner ngày 20/12/2026.** [Emulator](https://github.com/hazandz/mecanum_autonomy_ws/blob/a3bfa8fb7a5e88950be6b866a460fafd6bb1a337/ros2_ws/src/mecanum_base_bridge/mecanum_base_bridge/sim_eval_wheel_odometry_emulator.py#L103) và [test KIN](https://github.com/hazandz/mecanum_autonomy_ws/blob/a3bfa8fb7a5e88950be6b866a460fafd6bb1a337/ros2_ws/src/mecanum_base_bridge/test/test_sim_eval_wheel_odometry_emulator.py#L400) sửa và kiểm S2R-02-F01. R1 có thể phát raw odom sớm một mẫu trong sim_eval. R2 bác timestamp bằng mốc tin cậy ngay cả sau lỗi. K-DUP đạt 10/10, phục hồi đạt 480/480 và kiểm từng duplicate cũng đạt 480/480. Bốn suite đạt 163/163, audit F01 PASS_OFFLINE. Đề nghị V2 đối chiếu các lượt Step07 dùng `/wheel/odometry_raw` qua `ros2_ws/src/mecanum_base_bridge/mecanum_base_bridge/sim_eval_wheel_imu_ingress_node.py`. Chưa chứng minh ảnh hưởng EKF thực tế hoặc SLAM thật. Không tự đồng bộ vào B2.3.

**DP02_REPORTED** · Mốc R1 [ad348a3174a2cab6189bcfce4360f1e590e67585](https://github.com/hazandz/mecanum_autonomy_ws/commit/ad348a3174a2cab6189bcfce4360f1e590e67585) có 107 test. DP-02 kiểm 7.951 cặp LiDAR, 15.902 lượt và hash 19/19 tệp lịch sử. Các đường dẫn observation dưới đây tính từ `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/observations/`.

- `lidar_ray_classification.py`, F02 N193 inclusive với first −3.13892, step 0.03236, last 3.0742 rad. Tia 97 bằng 0,2 m, 98–99 bằng +Inf, còn lại 4 m. Tâm hữu tỷ binary64 là −3/2^54 rad, tính tuần tự ra 0. N169 có cùng cơ chế. N111 mở lệch tâm khoảng −2,498×10⁻¹⁶ rad. V2 cần chốt số học tâm, biên sector, đảo chiều, B2 float32, zero, no-return và vùng mù cùng consumer `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/safety_supervisor_node.py`. Chưa chọn ngưỡng.
- EV-005, `pi-final-measurements.tar.gz`, member `./laptop-power-off.pcap0` có SHA-256 `55bd3c36562628b0daebe403dac258604349224d32232ede44a6d9ee53cf3fa9`. Phục hồi 49 mảng 350 tia, 48 bản tin đủ intensities, 3.015/17.150 giá trị zero. Chưa xác nhận cấu hình hiện tại. Không chuyển zero thành khoảng trống hoặc công nhận phép đo VALID.
- `local_training_reference.py:178` chia 10, `step07_research_acceptance.py:289` chia 5, Gate B truyền mét trước bước ghép. Cần chốt nguồn điểm, transform, đơn vị, model và normalizer. Với `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/core/evaluation_attempts.py`, cần nguồn duyệt, đồng hồ đối chiếu được và sổ lượt độc lập.

**S2R-02-F13 · Workspace báo cáo trên R1, chỉ bàn giao V2.** [Gate B dòng 345–350](https://github.com/hazandz/mecanum_autonomy_ws/blob/ad348a3174a2cab6189bcfce4360f1e590e67585/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/observations/step07_gate_b_observer_node.py#L345-L350) gọi `validate_observation_inputs` thiếu `fixture_claims`. [Validator](https://github.com/hazandz/mecanum_autonomy_ws/blob/ad348a3174a2cab6189bcfce4360f1e590e67585/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/observations/v3_snapshot_validation.py#L68) so claim thực với mặc định None. Khi adapter có topic/type cụ thể, probe thuần của Workspace bị bác cả với 4/5 m và 0,5/0,5. Khi claim fixture khớp, `v3_observation_assembler.py` có thể tạo float32[81] 324 byte kể cả giá trị mét. Đề nghị V2 kiểm riêng việc xác minh nguồn và chuẩn hóa đơn vị. Không dùng fixture để bỏ qua kiểm tra. Step07 Research dùng `make_observation` riêng. Chưa chứng minh lỗi runtime. R2 không sửa Gate B.

## INT-KIN-01 · Bàn giao sau selective integration

2026-12-20T13:27:00+07:00 · ICT · [Integration da3eea71477c463add20227cfaad63fe122b737c](https://github.com/hazandz/mecanum_autonomy_ws/commit/da3eea71477c463add20227cfaad63fe122b737c) · Tree `fa92dab6603c9e3c033fab2beb15c220d3f00f4a`

**CLI 2 đã xác minh Git và đọc source tĩnh.** F01 đã tích hợp offline. R2 đầy đủ vẫn ở nhánh riêng. Không tự đồng bộ sang B2.3.

`/sim_eval/wheel_joint_states` → `SimEvalWheelOdometryEmulator` → `/wheel/odometry_raw` → EKF → `/odometry/filtered`

- [Ingress](https://github.com/hazandz/mecanum_autonomy_ws/blob/da3eea71477c463add20227cfaad63fe122b737c/ros2_ws/src/mecanum_base_bridge/mecanum_base_bridge/sim_eval_wheel_imu_ingress_node.py#L39-L72) chỉ phát khi emulator trả sample. [EKF](https://github.com/hazandz/mecanum_autonomy_ws/blob/da3eea71477c463add20227cfaad63fe122b737c/ros2_ws/src/mecanum_nav_bringup/config/state_estimation/ekf_sim.yaml#L15-L18) chọn vx, vy từ wheel odometry.
- [Step07 Research](https://github.com/hazandz/mecanum_autonomy_ws/blob/da3eea71477c463add20227cfaad63fe122b737c/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/observations/step07_research_observer.py#L141-L145) theo dõi trực tiếp cả raw và filtered odometry. [Kiểm tra freshness](https://github.com/hazandz/mecanum_autonomy_ws/blob/da3eea71477c463add20227cfaad63fe122b737c/artifacts/simulation/step07_nav2_baseline_campaign/tools/run_step07_research_acceptance.py#L1027-L1039) dùng giới hạn 200 ms cho wheel odometry theo cả thời gian ROS và thời gian nhận steady.
- [CAPTURE_TOPICS mặc định](https://github.com/hazandz/mecanum_autonomy_ws/blob/da3eea71477c463add20227cfaad63fe122b737c/artifacts/simulation/step07_nav2_baseline_campaign/tools/run_step07_research_acceptance.py#L39-L46) có `/wheel/odometry_raw` nhưng thiếu `/sim_eval/wheel_joint_states`. Raw odometry không ghi lại các mẫu đầu vào bị loại. Cần kiểm tra danh sách topic thực thu và dữ liệu bổ sung từng lượt trước khi đánh giá khả năng tái tạo chuỗi gốc. Chưa đủ căn cứ vô hiệu hóa evidence lịch sử hoặc yêu cầu chạy lại toàn bộ Step07.

### WORKSPACE_REPORTED · B2.3 ngày 20/12/2026

Workspace đối chiếu `roadmap-b-b23-local-training-integration` tại `e9e1cc0244e0026d36d6957ee98b175b567da573`. Với tốc độ bánh tổng hợp tương ứng yaw rate 0,1 rad/s, emulator B2.3 trả 0,05 rad/s và integration mới trả 0,1 rad/s. B2.3 còn hành vi duplicate cũ trong phép kiểm này. CLI 2 không kiểm trực tiếp B2.3 trong gói tracking.

LOCAL training có đường noisy odometry riêng. Sự hiện diện của emulator chưa chứng minh LOCAL sử dụng nó. Đề nghị V2 xác định nguồn thực dùng trước sim_eval và đối chiếu phiên bản source, module đã cài, cấu hình và evidence khi có quyền. Không yêu cầu dừng hoặc đồng bộ B2.3 ngay.

### WORKSPACE_REPORTED · LiDAR tổng hợp 500 tia

Workspace đặt vật cản 0,2 m lần lượt ở từng tia, các tia khác 4 m. Sau lượng tử hóa metadata float32, số vị trí Step07 Research xếp khác sector danh định như sau.

| Hình học tổng hợp | Vị trí khác sector |
| --- | --- |
| 499 khoảng, lặp endpoint | 2/500 |
| 500 khoảng, phase 0 | 3/500 |
| 500 khoảng, half-step | 0/500 trong fixture này |

Với phase 0, tia 0 chuyển từ sector 0 sang 71, tia 125 từ 18 sang 17 và tia 250 từ 36 sang 35. Classifier offline bác cả ba bộ metadata đã lượng tử hóa theo profile và tolerance của fixture. Chưa xác minh LaserScan thực trên đường truyền, driver X3 hoặc ngưỡng vận hành. Kết quả này chưa đủ để chọn half-step hay đổi contract.

**Đề xuất chờ quyết định.** Đối chiếu B2 và X3 riêng, xem xét decoder theo profile B2 khi có evidence. Quy tắc góc MEASURED cần phê duyệt riêng. Giữ 72 sector và observation 81D. F13 và chuẩn hóa reference tiếp tục bàn giao V2. Quản trị Evaluation nằm ngoài gói này.
