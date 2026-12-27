# HARDWARE-SLAM-CALIBRATION-02 · 27/12/2026

**Kết luận** — Đã xác định dấu hiệu đảo trái/phải ngay tại /scan của Pi và kiểm chứng chiều đúng trong phép tĩnh D04 với inverted=true. Bìa bên trái đổi từ −93,13° sang +94,1°, cặp trước vẫn gần trục +X và vật phải mới hiện ở −84°. Đổi yaw chung không thể đổi thứ tự có hướng. Đây là một nguyên nhân có bằng chứng cho hiện tượng sai phía. Chưa kết luận nguyên nhân duy nhất của tường chồng khi xoay.

**Tiến độ** — Owner đã duyệt và tôi đã lưu đúng một thay đổi trên Pi, không khởi động lại. Bốn lượt cảm biến độc lập về quyền chạy, 2.754 scan, 6.016 mẫu IMU, 12 bản tin calibration. D03 không đạt điều kiện khoảng cách định trước, phân tích bổ sung được tách riêng. D04 kiểm hướng với vật phải bổ sung. Chưa xác minh SLAM khi di chuyển.

**Owner cần thực hiện hoặc quyết định** — Không còn thao tác cho phiên quét. Giữ POWERED_MOTION_BLOCKED. Không dùng mapping để thử cảm biến. Chặng kế tiếp cần xác minh lắp sensor và TF, nhận dạng MCU, ngắt cả hai driver, watchdog và điều kiện thu tick thô trên giá. Mọi runtime khác cần packet mới.

## D04 và thay đổi Owner đã duyệt

D04 chạy một lần trước khi lưu, dùng bản tạm trong thư mục D04 trên Pi. Dòng lệnh thực tế của PID 7140 trong 04_lidar/d04_pilot.txt trỏ tới đúng bản có SHA-256 06f7b763877ea6a9ea497f59a4304da68677ca4d551d8d734ee32c088f46d46a. Firmware và hệ truyền động không tham gia. D04 kiểm hướng bằng một vật phải mới, không dùng để fit. Hai nửa trong cùng một bố trí kiểm độ lặp lại, không phải hai thí nghiệm độc lập.

| Vật theo Owner | D03, inverted=false | D04, inverted=true | Scan có ít nhất 3 tia trong cửa D04 |
|---|---|---|---:|
| Cặp trước | +5,88° | −3,70° / −3,68°, gần nhất khoảng 0,416 m | 100 + 100 |
| Bìa trái | −93,13° | +94,06° / +94,10°, gần nhất khoảng 0,391 m | 100 + 100 |
| Vật phải mới | Chưa đặt | −83,95° / −83,97°, gần nhất khoảng 0,172 m | 78 + 81 |

Hai nửa cùng chiều theo cửa góc và khoảng cách của D04, mỗi vật có trên 100 scan tổng. Vật phải không có tia trong cửa ở 9/200 scan. Không dùng dữ liệu này để kết luận phát hiện vật bảo đảm. [Đồ thị đối chứng](../04_lidar/d04_events/contrast.png) dùng tọa độ đo trong lidar_frame. [Kiểm tra độc lập](../04_lidar/d04_events/independent.log) giải CDR qua struct. Ngoài cửa ±25° quanh vật phải, trung vị chênh lệch tuyệt đối giữa hai đường range trung vị là 92,5 mm nếu giữ chỉ số, 1,0 mm khi đối chiếu chỉ số theo phép đảo góc của SDK có xét ceil. Chỉ so đặc tính cảm biến, không phản chiếu hay scale map. Khoảng cách do Owner ước lượng, chưa biết bất định. Không suy ra hiệu chuẩn range hoặc yaw tuyệt đối. Việc đổi cờ giải quyết hướng trong phép tĩnh, chưa phân tách được quy ước SDK và chiều lắp vật lý.

D04 210 scan, 340 tia, 11,669 Hz, tuổi header trung vị 86,054 ms. SDK vẫn có 2 lỗi checksum lúc khởi động và 210 cảnh báo vượt lưới. Ô invalid 9,574% so với D03 3,443%, hai cảnh có vật cản khác nhau. Sau pilot, trong cửa mới bên phải 45,64% invalid, ngoài cửa 3,78% so với 3,90% ở D03 theo chỉ số đối chiếu. Không quy toàn bộ chênh lệch cho cờ inverted. Chưa có pose ngoài, TF đồng thời, replay, đo động hoặc map sau sửa.

### Trạng thái cuối thay cho các ghi chú chuẩn bị trước D04

Owner duyệt lưu sau D04, không khởi động lại. Đã thay chính xác một dòng tại ~/ydlidar_ros2_ws/config/x3_real.yaml trên Pi. File 626 byte, mode 0664, cùng chủ sở hữu. [Diff đã áp dụng](config_diff.patch) chỉ đổi inverted false → true. reversion=false, fixed_resolution=true, TF, tất cả giới hạn và manifest MCU giữ nguyên. Tệp 08_calibration_candidate/config_diff.patch là phương án lưới riêng, **không áp dụng**. Không công nhận bản đồ cũ tương thích. Nonzero command không được tạo.

Đọc lại qua phiên SSH khác khớp từng byte với D04, kiểm YAML thay đúng một giá trị bool. Script slam-hardware tham chiếu đúng đường dẫn. Chưa kiểm runtime nạp từ đường dẫn chính sau khi lưu vì Owner yêu cầu không khởi động lại. Bản gốc trên Pi ở ~/hardware_slam_evidence/HW-SLAM-CAL-02-20261227-200054/config_apply/original.yaml. Xem [rollback](rollback.md). Đã kiểm PID, fuser, SHA sau dừng và sau lưu. D04 thoát 0. Tổng evidence Pi 15.540.217 byte.

## Phạm vi, tệp và authority

AUDIT_STATIC, OFFLINE_IMPLEMENTATION ngoài production và APPROVED_RUNTIME giới hạn cảm biến. Đã kiểm tra SSH trực tiếp, source, install, log, thiết bị, bộ nhớ, đĩa, phiên trước và bốn lượt tách biệt. Không dùng Ubuntu Codex plugin. Đọc Architecture SHA-256 432eeac363a595cfcf7e81c4b66054fb674dba140a2ef3cffecd617ab8136204, AGENTS, governance, ACR, các file S2R tại 72d70fbe028f07beb6f500abf0c41e4b0e34aea5. Đường dẫn và hash nằm trong [inventory](../01_inventory/authority.txt), [cấu hình](../01_inventory/active_configuration.json), [bảng đối chiếu từng file](../01_inventory/matrix.csv), [256 bản sao](../02_backup/original_hashes.sha256) và [ghi chú kỹ thuật](TECHNICAL_NOTES.md). Cả bốn lượt dùng Cyclone domain 0 LOCALHOST trên Pi, không tạo participant trên laptop, không dùng domain 42, không GZ_PARTITION. Không mở DDS qua hotspot.

## Kết quả trước khi thay đổi

| Lớp | Đã xác minh trong phạm vi | Còn thiếu sau đo |
|---|---|---|
| LiDAR | 2.754 scan nguyên bản. D01B 350 tia, D02, D03 và D04 340 tia, 11,66–11,67 Hz, khác 6 Hz cấu hình | Chuẩn khoảng cách, hướng lắp và phép kiểm góc độc lập |
| Cảm biến và TF | Log trước ghi X −31,765 mm, Z 140 mm, yaw 0. D01B IMU và scan đúng tên frame | Không có TF đồng thời hay tọa độ gắn đã đo |
| Encoder, odom, yaw | Thuật toán K=0,203 m đúng ở nguồn và Python cài. MCU chưa biết | CPR, dấu, trượt, yaw và pose thật |
| IMU | 6.016 mẫu trong 120,302 s. Trung bình gyro Z −0,000208 rad/s, SD 0,005348 rad/s. Tích phân −1,413° | Không có mốc quay. Status 0/3/0/0 cho sys/gyro/accel/mag |
| EKF | YAML chọn vx/vy/wz wheel và wz IMU | Không đo output đồng thời |
| SLAM, hình học, overlap | Lịch sử một scan queue full. Không thể dùng ảnh hoặc log rời để xác nhận nguyên nhân | Không cặp map tương đương, không có ba mốc đo, chưa chạy I01–06 hay reload |
| Thời gian, relay | D01B tuổi header scan trung vị 86,131 ms. Viewer cũ có extrapolation 4,115 ms và thay 1.348 mục cache | Không biết loss toàn chuỗi hoặc latency acquisition đến actuator |
| Lưu trữ, mạng | Không thấy lỗi I/O trong boot đã đọc. 54 tệp sau truyền khớp SHA-256. Raw Pi giữ nguyên | Chưa đo tải mapping đồng thời, SMART hoặc khả năng chịu tải khi truyền dài |
| M01–M12 và GAP | 12 dòng và 19 GAP đối chiếu, có số đo giới hạn M02/04/12 | 0 trạng thái canonical thay đổi |

Chỉ D04 kiểm bản mới. Không có map sau sửa. Xem [ma trận nguyên nhân](ROOT_CAUSE_MATRIX.csv), [đồ thị hai cảnh](../04_lidar/d03_events/exploratory.png), [IMU](../04_lidar/metrics_bg/imu.png), [đề xuất lưới chưa áp dụng](../08_calibration_candidate/README.md), [M01–M12](../11_sim_to_real_ppo/M01_M12_evidence.csv), [GAP](../11_sim_to_real_ppo/gap_mapping.csv) và [tham số có provenance](../11_sim_to_real_ppo/S2R_PPO_PARAMETER_CANDIDATES.json). Không dùng các số liệu này làm giới hạn vận hành.

## Checks và giới hạn

277 test Python offline đạt, loại hai test khởi tạo ROS. CTest host đạt 38/39, lỗi môi trường interop. Hai test interop riêng đạt sau khi dùng rfc8785 có sẵn. 506 vector FK/IK tổng hợp đạt. Không dùng test offline để nâng trạng thái. Đã đối chiếu CDR độc lập, độ liên tục stamp, hash và số bản ghi. D01B có bất thường khi dừng BNO055. D02 thiếu thao tác. D03 không thỏa tiêu chí khoảng cách. Không chạy lại. Không cấp điện dẫn động, không Joy giả, không /cmd_vel, UART STM32, rearm, hardware/mapping launch, RViz, Nav2, Gazebo, HIL, train hay sửa firmware. Không thay STOP, giới hạn, manifest, file production, governance hoặc bản đồ. Không commit/push. Git diff --check và --cached --check ở workspace SLAM không phát hiện lỗi, trạng thái và hash dirty diff không đổi.

## PLAN_UPDATE_PROPOSAL

HARDWARE-SLAM-CALIBRATION-02 · slam-real-manual-test · HEAD/base quan sát 148fe4c4d812ee05670a15e2ed89348f5d3a86e5, dirty. Không tạo commit. Đối chiếu snapshot cec44a66697b6370cd3b2d720f68924b9058699e và bản S2R local. IMPLEMENTED_OFFLINE_ONLY cho công cụ ngoại tuyến, MEASURED_LIMITED cho dữ liệu thụ động. Đã có backup, oracle và bag cảm biến. Chưa có firmware identity, xác minh ngắt điện hai nhánh, watchdog, chuẩn hướng và chuẩn pose. POWERED_MOTION_BLOCKED, RUNTIME_NOT_APPROVED ngoài từng packet đã tiêu thụ. Tiếp theo cần đo extrinsic và TF rồi mới đến encoder, yaw và SLAM. Không sửa Plan hoặc Ledger.
