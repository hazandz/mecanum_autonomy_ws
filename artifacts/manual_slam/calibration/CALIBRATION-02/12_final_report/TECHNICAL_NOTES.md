# Đối chiếu kỹ thuật ngày 27/12/2026

## Điều kiện và nguồn

Đọc DOCX bằng XML, AGENTS, kế hoạch, Registry, Ledger và ACR tại checkout SLAM. Xem 01_inventory/authority.txt cho hash, vị trí và trích đoạn. Kiểm kê 01_inventory, bảng source và install matrix.csv, thay đổi sẵn có status_before, dirty_stat.txt, dirty_digest.txt và source.sha256. Dữ liệu gốc 02_backup giữ đường dẫn máy. Không dùng prototype legacy. Không thay đổi Ledger.

Laptop Ubuntu 24.04.4 x86_64 kernel 7.0.0-44, RAM 15 GiB, swap dùng 1,2/4 GiB, NVMe còn khoảng 3 GiB lúc đầu. Giới hạn thu mới 256 MiB. Package throttle count 1473 là bộ đếm tích lũy. Có worker điều phối B23/S2R/PPO PID 242183. Không dừng job. Pi Ubuntu 24.04.5 aarch64 kernel 6.8.0-1068-raspi RAM 3,9 GiB không swap, NVMe ext4 còn 107 GiB. Không thấy lỗi I/O boot qua journal truy cập được, chưa xác minh SMART. Pi 44,65 °C đầu, 49,05 °C giữa D01B, throttled=0x0. Recorder khoảng 9% CPU, RSS 67.368 KiB, BNO 9,6%, X3 0,9% tại snapshot. wlan0 không thấy lỗi/drop trong bộ đếm lúc kiểm kê, không chứng minh đường truyền không mất gói. NTP báo đồng bộ, offset hai máy chưa đo. Không truy cập được ~/mecanum_runtime_evidence. Các thư mục khác không được coi là inventory toàn máy.

Pi không có Git trong workspace SLAM. So source/install theo byte. Git laptop có 10 tệp tracked đổi và các tệp untracked. Không giả định HEAD trùng máy chạy. Khác biệt Joy Pi A/B/X/Y/L1/R1 = 0/1/3/4/6/7 so với -1 trên laptop. heartbeat.py khác câu mô tả lỗi, không đổi nhánh logic được so. Có khác README và package.xml. Không xác minh nút, Joy hiện tại hoặc dây. Bản laptop viewer loại joint LiDAR và chỉ giữ CAD bánh, camera. Fixed Frame map, TopDownOrtho, target base_link, angle 0 là mặc định, không xác nhận góc camera người dùng đã chỉnh.

## Điều khiển và an toàn

- ACR-MANUAL-SLAM-DIRECT-JOY-CMD-VEL là candidate ngoại lệ bench. Không dùng làm quyền bypass contract chính. Mapping tự gọi rearm và enable. Log 19:50 đã qua neutral và khi dừng ghi SOFTWARE_DISARMED_NOT_PHYSICAL_ESTOP. Không khởi động đường này. Không tìm thấy STOP 0,92 m trên đường mapper đã đọc, chưa xác minh áp dụng ngoài đường đó, không thay đổi.
- Manifest mô tả gate E-stop NC, PB10 và hai TB6612. Owner báo hai STBY chung PB10. safety_io.c kéo enable thấp, dừng PWM, hướng đều thấp, read_estop_aux trả false. Chưa chứng minh đường ngắt độc lập. Nguồn cắt khi đo do Owner xác nhận, không phải kiểm thử M08.
- main.c:522–525 truyền điều kiện profile_valid == 0 để bật watchdog. control_safety_runtime.c:55 bỏ kiểm expiry khi tắt. 03_safety/derived_config.h sinh lại offline cho profile_valid=1. Tracking 16384 có thể nonfatal. Heartbeat healthy không chứng minh dừng. Nếu xác minh MCU đúng profile vô hiệu expiry thì cần FIRMWARE_CHANGE_REQUIRED trước powered motion. Chưa có bằng chứng để tuyên bố điều đó cho bản nạp.
- UART v1, manifest liên kết JCS RFC8785 có domain separator. Cả hai symbol 32 byte ở offset file 0x82f8 và 0xd0a4 trong ELF là c0e4941d… (manifest slam_manual_bench). Manifest watchdog của launch là f8b8c4f6… Xem elf.txt và pi_api.txt. Không suy ra MCU mismatch từ hai file rời. Không tìm thấy header generated gốc trong phạm vi kiểm. Không suy diễn version từ tên tệp.
- Joy khởi đầu 40%, deadzone 0,12, full 0,20, chọn mức và activation, chuẩn hóa đỉnh bốn target gồm cả dịch và quay tới 2000 × mức × activation tick/s. Trần danh định ban đầu 800 khi activation=1, không phải tốc độ khuyến nghị. 172 RPM đầu ra tương đương 2686,64 tick/s. PID4 cũ có dữ liệu tới 1400 theo chú thích nguồn. Tại 2000, u0 + kv × 2000 nằm khoảng 476–502 permille trước phản hồi, vượt trần 400. Không kết luận trượt từ đó.

## Encoder và yaw

- main.c:102 thứ tự TIM2,5,1,4. TI12 và counter 32,32,16,16 bit lấy mẫu TIM10. encoder.c mở rộng modular sang int64, loại đúng nửa dải và tràn. telemetry.c:77–78 chuyển số đếm gốc. Feedback PID áp sign riêng, WheelOdometry áp một lần lên delta gốc. motor_logic.c cho hướng tiến IN1 thấp ở FL/FR, cao ở RL/RR. Không biến cực tính pin thành dấu encoder.
- Wheelbase 0,216 m, track 0,190 m, K=0,203 m, D=0,097 m, CPR=937,2 theo manifest. Xacro bánh tại ±0,11109 m cho track 0,22218 m, K=0,21909 m, không phải kích thước đã đo. 11 × 4 × 21,3 = 937,2. Khoảng 906 là số lịch sử, cùng số đếm nếu đổi sang 906 thì quãng đường và yaw tính ra tăng 3,44%. Không sửa CPR. S2R 72d70fb đã chia đôi tổng trong emulator, bản SLAM cũ chưa chia. Không nằm trong chuỗi wheel thật.
- bridge_node.py:180–191 đóng stamp theo ROS khi lấy report. WheelOdometry dùng MCU dt và tích phân SE(2), đổi baseline khi discontinuity, boot, epoch, sequence không liền, MCU time không tăng hoặc ROS stamp lùi. Stamp ROS bằng nhau được chấp nhận. Có thể bỏ mất chuyển động qua khoảng đứt. Chưa có log raw để định lượng.
- uart_config_only_bench.py ghi counter_observations, không gửi COMMAND, nhưng có gửi một CONFIG. Chỉ chuẩn bị sau khi biết MCU vừa boot chưa nhận CONFIG, đúng reset_epoch/config_sequence, cách ly hai driver, giá đỡ vững, UART exclusive, hash phù hợp và packet riêng. Không cấp cờ xác nhận giả. Cần loại cả sequence gap dù công cụ chỉ kiểm tăng.

## TF và SLAM

Log trước khi Codex chạy có hai static publisher từ base_link đến lidar_frame và imu_link. LiDAR xyz (−0,031765, 0, 0,14) m, cả hai quaternion đơn vị, IMU xyz 0. Chưa đo lắp. ACR_SHARED_LIDAR_FRAME_TF_OWNERSHIP_V1 đòi robot_state_publisher trong Navigation V1 và Observation V3. Không dùng ngoại lệ static bench để công nhận hai profile này. Không có TF giả trong phép đo.

EKF YAML 30 Hz, timeout 0,2 s, 2D, world odom, base_link, publish_tf true. Wheel vx/vy/wz có variance 0,10/0,10/0,15, IMU chỉ wz với variance 0,04. Queue 10 mỗi nguồn. Không fusion yaw tuyệt đối theo file này. Chưa chứng minh toàn bộ tham số hiệu lực phiên trước.

SLAM Toolbox 2.8.5 mặc định launch lấy config/manual_slam/mapper_params_online_async.yaml trong share, không tự quy file mapper_params_online_async_real.yaml rời là active. 0,05 m/ô, max 8 m, throttle 1, period TF 0,02 s, interval map 1 s, minimum_time_interval và timeout 0,2 s, tf_buffer_duration 10 s, matcher và loop bật, minimum travel 0,3 m hoặc 0,3 rad theo hai tham số, buffer 10 và 10 m, chain 10. Không số nào xác nhận chất lượng matching.

## Hai phép ghi độc lập tại Pi

D01 không chạy. D01B và D02 dùng 2 guard khác nhau, không retry. Tệp packet, chấp thuận và dấu consume trong 03_safety. Dữ liệu CDR sqlite3 và index chứa wall, monotonic, header, RMW source/received trong 04_lidar. QoS metadata bag để trống, dùng pilot.json, graph*.json, end.json đo từ graph. Không suy ra graph mapping từ graph sensor-only.

| Chỉ số | D01B | D02 |
|---|---:|---:|
| Số scan | 1389 | 945 |
| Thời gian nhận đầu tới cuối (s) | 119,057 | 80,942 |
| Tần số theo monotonic (Hz) | 11,658 | 11,663 |
| Tia / scan | 350 | 340 |
| Trung vị scan_time (ms) | 85,759 | 85,749 |
| Trung vị / p99 inter-arrival (ms) | 85,758 / 89,115 | 85,745 / 89,516 |
| Trung vị / p99 tuổi header (ms) | 86,131 / 89,479 | 86,055 / 89,816 |
| Lỗi checksum SDK trước scan đầu | 2 | 7 |
| Cảnh báo vượt số điểm cố định | 0 | 945 |

Cả hai lần có lỗi đọc baseplate, không khẳng định nhận dạng thiết bị từ đó. Không nhầm lỗi checksum lúc khởi tạo X3 với UART STM32 hay SHA-256 của file. Không có lỗi checksum trong các đoạn log sau khi bắt đầu quét. Driver ROS 1.0.1, SDK 1.2.20. Lưới từ −π đến +π, dương, ngưỡng [0,10, 8] m. Không dùng 6 Hz, sample_rate 3 hoặc 340 tia làm hằng số đo. Thời gian scan đầu và time_increment đầu bằng 0. Không có rollback/trùng header trong các chuỗi đã kiểm. Không có số thứ tự publication ở RMW D01B. Số scan mất thực tế chưa biết.

- D01B bỏ 10 pilot khi đánh giá tia. 13.474/482.650 ô bằng 0 (2,792%), không NaN hoặc Inf. Hai chỉ số 0 và 217 không bao giờ hợp lệ. Trung vị độ lệch chuẩn thời gian ở 312 tia hợp lệ ít nhất 95% là 1,215 mm. Đây là độ lặp trong cảnh cụ thể, không phải độ chính xác hoặc noise cảm biến thuần. D02 có 7.275/321.300 ô bằng 0 (2,264%), không NaN/Inf. Chỉ số 0,147,210 luôn vô hiệu. Đầu −π và cuối +π gần trùng hướng. Chưa chứng minh vùng mù vật lý.
- D02 không có mốc do Owner chưa kịp thao tác. Cự ly nhỏ nhất 0,369 m. So với trung vị 55 scan đầu, giảm tối đa 0,032 m tại các tia có nền hợp lệ. Không có cụm gần đồng nghĩa thiếu chuẩn. Xem d02_events/D02.png. sequence.png là đồ thị rỗng của bộ tìm cụm.
- SDK CYdLidar.cpp:601–635 tính time_increment theo số điểm đầu vào, góc theo kích thước lưới. Dòng 714–725 cộng π với reversion và đổi θ thành 2π−θ với inverted trước chuẩn hóa. Cả hai cờ false. Dòng 764–780 cắt cuối hoặc lặp điểm cuối khi fixed_resolution=true. Node ROS dòng 233–249 dùng ceil và ghi đè vào ô, ô không ghi còn 0. D02 có 602 lượt 343, 182 lượt 342, 160 lượt 344 và 1 lượt 341 so với lưới 340. Tổng dư 2811 điểm đầu vào, không đồng nghĩa 2811 tia hợp lệ mất. Sau mẫu đầu, 944/944 tỷ số scan_time/time_increment làm tròn khớp log. Trung vị (N−1)×time_increment trừ scan_time là −1,000 ms D02 và +1,500 ms D01B. Không coi thứ tự ô ROS là thứ tự thu quang học đã xác minh. Cần thử độc lập trước khi dùng cho bù méo. Không có bằng chứng chứng minh cắt điểm gây chồng map.
- D01B, scan có một nguồn BEST_EFFORT depth 5, IMU và calib một nguồn RELIABLE depth 10, recorder BEST_EFFORT 5, VOLATILE. Không có publisher command hay TF ở snapshot. Tuổi header, delta RMW và inter-arrival đo riêng, không phải end-to-end. Xem metrics_bg/timing_statistics.csv và oracle.log. Trung vị RMW source đến callback scan chỉ 0,285 ms so với tuổi header 86,131 ms. Không thể đổ toàn bộ tuổi header cho DDS.

## BNO055 và giới hạn kiểm chứng

BNO055 0.5.0, bus 1 địa chỉ 41 (0x29), mode 12, P1 (0x24,0x00), gyro chia 900, imu_link. SensorService ghi 0x83, gọi clock ở lúc tạo message và normalize quaternion. Chưa có chuẩn góc vật lý cho dấu, scale hoặc vị trí trục. D01B ghi 6016 mẫu trong 120,302 s, 49,999 Hz. Khoảng nhận min/median/p95/p99/max là 13,623/19,997/22,385/23,543/27,140 ms. Z trung bình −0,00020815 rad/s, SD mẫu 0,00534844 rad/s, trung bình 12 khối trong [−0,00031430, −0,00015525]. Tích phân hình thang theo header −1,413° khi đứng yên. Không phải góc quay thật hay bias dùng được cho mọi nhiệt độ. 0 quaternion sai norm tại ngưỡng 0,001. Cả 12 status sys/gyro/accel/mag là 0/3/0/0. Không xác nhận hiệu chuẩn đầy đủ. Bộ kiểm struct độc lập đọc 7417 bản ghi và tính lại gyro, số 0, timestamp và độ dài CDR.

Shutdown D01B có bất thường. SIGINT cho hai timeout wrapper, X3 thoát 0. Wrapper BNO còn sống sau 5 s, recorder gửi SIGTERM, wrapper trả −9. Driver log đã ghi shutdown và lỗi rosout khi context không hợp lệ. Không xác định độc lập mã thoát của node con. Sau đó không thấy PID liên quan hay chủ cổng theo fuser. D02 X3 thoát 0 sau SIGINT. Giữ raw cả hai trên Pi và laptop, SHA-256 khớp. Không gọi D01B là PASS trọn phiên.

## Lịch sử khác phiên

Log Pi trước đó 19:50:51 có một scan bị loại do hàng đợi đầy ngay sau activation. Laptop 19:51 có lỗi sampler GLSL và extrapolation tương lai 4,115 ms khi lookup lidar_frame đến map. Relay SSH domain 0 LOCALHOST cùng boot chỉ có bốn topic hiển thị. Exporter cuối ghi received/sent/replaced 13913/13912/0, receiver 13498/12150/1348 ở thời điểm khác. Không trừ hai bộ đếm. Đây là cache gộp, không phải tỷ lệ loss của LiDAR. Viewer không hồi tiếp vào matcher Pi. Không có bag đủ dữ liệu phiên 19:50 trong các đường đã kiểm. 06_imu_tf/timing_statistics.csv tách riêng lịch sử 11–12/12. Hiệu wall laptop trừ header có cả số âm, không sử dụng như trễ.

## Kiểm tra ngoại tuyến

277 test Python đạt, 2 loại do khởi tạo ROS. Lần thu thập test đầu thiếu rclpy, đã nạp overlay đúng. CTest trên host đạt 38/39, test interop không collect được vì môi trường CTest thiếu rfc8785. Hai test trong tệp đó chạy riêng với cùng peer C và thư viện sẵn có đều đạt. 506 vector tổng hợp qua shared library C host và WheelOdometry từ bản sao install Pi được kiểm với ma trận dựng từ từng tâm bánh, bình phương tối thiểu và kiểm wrap, CPR, chiều TF. 8 trường hợp đếm tổng hợp và 32 đoạn lỗi cho reducer. Không biên dịch bản nạp ARM, không mở cổng động cơ. Tệp log, script, input hash và đầu ra trong 01_inventory, 05_encoder và 00_session.

## D03 và phân tích khám phá tách biệt

D03 dùng packet khác, xác nhận riêng, vật đặt sẵn, cùng cấu hình X3, không IMU. 210 scan trong 17,908 s (11,671 Hz), 340 tia, 3,443% ô không hợp lệ. SDK báo 2 lỗi checksum khởi động và 210 cảnh báo lưới. X3 thoát 0, kiểm sau dừng không thấy PID và chủ cổng. Giữ nguyên hiệu lực tiêu chí D03. Cự ly nhỏ nhất 0,390 m. Không có hai cụm trong vùng 0,10–0,355 m. Không đủ chuẩn cho D03, không đổi ngưỡng sau đo.

Phân tích bổ sung dùng 945 scan D02 làm nền cho cùng lưới (không lấy làm ground truth vật lý). So median từng tia, giữ khoảng cách giảm trên 15 cm so với nền trên hơn 80% scan. Thử độ nhạy 10/15/20 cm. Không gán nhãn dựa trên hướng đang muốn kiểm. Dùng trung điểm dây nối hai đầu cụm, không coi độ dài dây là bề rộng vật thật.

| Cụm | Chỉ số tia | X, Y trong lidar_frame (m) | Góc | Gần nhất trên đường trung vị | Dây nối hai đầu |
|---|---|---|---:|---:|---:|
| 1 | 47–112 | −0,0210, −0,3846 | −93,13° | 0,3915 m | 0,531 m |
| 2 | 161–189 | +0,4259, +0,0438 | +5,88° | 0,4170 m | 0,227 m |

Cả hai cụm hiện diện 100/100 trong mỗi nửa với cả ba ngưỡng khám phá. Góc 1 trừ 2 là −98,19° và −99,01°. Đảo nhãn sẽ đảo dấu kết luận. Giả sử TF lịch sử chỉ dịch X −0,031765 m thì Y giữ nguyên. Không thu TF trong D03 nên đây chỉ là phép tính điều kiện. Góc yaw cố định không đổi thứ tự có hướng. Cần định danh vật ngoài scan và kiểm tra chiều lắp mặt trên/dưới. Không thể dùng chính tập này làm validation độc lập.

Owner sau đo xác nhận cặp trước khoảng 44 cm, bìa trái khoảng 40 cm, xe đứng yên. Điều này thay thế mô tả dự kiến trước gần và trái xa cho việc giải thích hậu kiểm. Nhận dạng phù hợp là cặp tương ứng cụm 2, bìa tương ứng cụm 1. Định thức hai vector hướng đơn vị theo thứ tự trước rồi trái lần lượt −0,990 và −0,988. Trong hệ thuận mong đợi phải dương. Thử 73 góc quay không đổi dấu. Có bằng chứng ủng hộ đảo chiều trong dữ liệu /scan tại Pi trước relay, chưa tách lắp vật lý với quy ước driver. Độ rộng thật và khoảng cách chuẩn chưa đo. Không hạ tiêu chí D03.

Xem 08_calibration_candidate/inverted_review.md cho đề xuất ưu tiên. 08_calibration_candidate/README.md là ý tưởng đối chứng riêng về lưới, không ghép hai thay đổi. Không suy diễn bản đồ cũ sửa được bằng chỉnh PGM.
