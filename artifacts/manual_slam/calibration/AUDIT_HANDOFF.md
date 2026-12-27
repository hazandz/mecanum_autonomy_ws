# HARDWARE-SLAM-CALIBRATION-02 và 03 · Bàn giao kiểm toán độc lập

**Kết luận** — X3 đã đúng chiều trong đối chứng tĩnh sau đổi inverted. Chưa có kiểm chứng chồng tường khi quay. Không có cơ sở đổi CPR hoặc nhân đôi yaw. POWERED_MOTION_BLOCKED.

**Tiến độ** — Bộ hồ sơ gồm [báo cáo 02](CALIBRATION-02/12_final_report/HARDWARE_SLAM_CALIBRATION_REPORT.md), [báo cáo 03](CALIBRATION-03/HARDWARE_SLAM_CALIBRATION_REPORT.md), [danh mục từng file, kích thước và SHA-256](MANIFEST.json) và [checksum](SHA256SUMS). MANIFEST.json liệt kê mọi file trừ chính nó và SHA256SUMS. SHA256SUMS bao gồm cả manifest.

**Owner cần quyết định** — Xem [đề xuất, điều kiện và rollback](CALIBRATION-03/CALIBRATION_CHANGE_PROPOSAL.md). Không tự áp dụng. Cần nguồn nhận dạng firmware và mốc boot độc lập trước một đợt encoder mới.

## Nguồn và ý nghĩa

Mục tiêu là tách phản chiếu scan, lỗi truyền động, cảm biến góc, thời gian và scan matching. Base Git hazandz/mecanum_autonomy_ws, slam-real-manual-test tại 148fe4c4d812ee05670a15e2ed89348f5d3a86e5. Đối chiếu audit cec44a66697b6370cd3b2d720f68924b9058699e và lane S2R 72d70fbe028f07beb6f500abf0c41e4b0e34aea5. Pi không có Git ở workspace SLAM. Laptop có 24 đường dẫn thay đổi sẵn ngoài phạm vi commit. [Ma trận](CALIBRATION-02/01_inventory/matrix.csv) và [identity](CALIBRATION-02/01_inventory/active_configuration.json) phân biệt source, install và phiên cũ.

ROS 2 Jazzy, domain 0 Cyclone LOCALHOST, X3 driver 1.0.1 SDK 1.2.20, BNO055 0.5.0 I2C bus 1 địa chỉ 0x29, mode 12, P1. Không tạo participant mô phỏng. Không chạy mapping, rearm hay thử động lực. [Gói và định danh phiên 03](CALIBRATION-03/runtime_provenance.json) chỉ là hồ sơ đã dùng. Không tái sử dụng quyền.

## Phương pháp, kết quả và điểm còn mở

- CALIBRATION-02 dùng vật trước, trái và đối chứng phải bổ sung. Khoảng cách do Owner ước lượng. D03 không đạt cửa đặt trước nên chỉ xét hậu kiểm. D04 đúng chiều trong lidar_frame trước relay. Xem [biểu đồ](CALIBRATION-02/04_lidar/d04_events/contrast.png), [diff đã lưu](CALIBRATION-02/12_final_report/config_diff.patch) và [rollback](CALIBRATION-02/12_final_report/rollback.md). Chưa khởi động lại X3 từ đường dẫn chính. Đề xuất lưới của 02 dùng nền cũ, chỉ xem xét bản của 03.
- [Firmware](CALIBRATION-03/FIRMWARE_IDENTITY_REPORT.md) phân biệt hai ELF, manifest và CONFIG_STATUS cũ. A1 dừng trước mọi lần ghi, không có số vòng tham chiếu. [CSV từng bánh](CALIBRATION-03/ENCODER_CALIBRATION.csv) giữ ô trống cho kết quả chưa đo. [Kiểm toán động học](CALIBRATION-03/MECANUM_KINEMATICS_AUDIT.md) dùng phép chiếu hình học và replay tick, không có pose chuẩn.
- [IMU](CALIBRATION-03/IMU_YAW_CALIBRATION.csv) dùng mốc hình học ngoài, chiều trái dương. Dữ liệu đứng yên từ D01B. Không dùng quaternion hay EKF làm chuẩn. Không dùng quay tay để suy hệ số trượt.
- [Ma trận A–J](CALIBRATION-03/SLAM_ROOT_CAUSE_MATRIX.md), [M01–M12](CALIBRATION-03/M01_M12_evidence.csv), [19 GAP](CALIBRATION-03/gap_mapping.csv) và [giới hạn S2R](CALIBRATION-03/S2R_PPO_MEASUREMENTS.md). Thiếu đồng bộ TF và pose chuẩn trong mapping. Không có nghiệm thu hay phân phối DR.

## Kiểm toán lại ngoại tuyến

1. Từ thư mục chứa file này chạy `sha256sum -c SHA256SUMS`. Kiểm manifest, các file CSV, plot, log lỗi và diff. Kiểm Git bằng `git show --stat HEAD` và so parent với base trên ở chính commit bàn giao.
2. Nguồn laptop nằm trong `~/hardware_slam_evidence/HW-SLAM-CAL-02-20261227-200054/` và `~/hardware_slam_evidence/HW-SLAM-CAL-03-20261227-204221/`. MANIFEST.json ghi đường dẫn tuyệt đối và hash hai chỉ mục gốc. Từ từng thư mục gốc, dùng sha256sum -c với chỉ mục tương ứng. 02 có 716 mục. provenance.csv ghi hash trước và sau chuẩn hóa kết thúc dòng cho bản phát hành. 03 liệt kê raw, guard, công cụ và kiểm tra chọn lọc. Các bag sqlite3, ELF, backup, cấu hình và log đầy đủ giữ tại máy. Không có quyền chạy lại từ gói Git.
3. Kiểm tĩnh UART với uart_sessions.csv, uart_ticks.csv và replay.csv. Từ bản sao evidence độc lập, tạo thư mục làm việc trống, đặt 10 JSON lịch sử vào pi/, tạo deliver/CALIBRATION-03/. Gọi history.py với đối số là thư mục chứa wheel_odometry.py của bản sao install trên Pi từ 02. elf.py nhận thư mục sao lưu chứa hai ELF và hai manifest, cần PyYAML và rfc8785.
4. Dùng thư mục làm việc mới để không ghi đè. Với ROS Jazzy đã source, đặt bản sao raw/F04*/ ở đúng đường dẫn tương đối. Chạy imu_analysis.py với mã lượt, hoặc D01B kèm đường dẫn gốc 02. Công cụ chỉ đọc CDR, không init ROS. Đối chiếu ba trục, khoảng header, bias đầu, cửa tích phân, unwrap và status. checkimu.py kiểm số từ CSV bằng math.fsum. Không phát lại rosbag lên graph.
5. Các diff trong 03 chỉ để review. Không dùng ros2 launch, không gửi UART, không nạp firmware. Mọi thay đổi, phiên mới và chuyển trạng thái đều phải được duyệt riêng.
