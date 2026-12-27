# F03 · Kiểm toán động học Mecanum

## Miền đối chiếu

Dùng geometry của manifest trên Pi, thứ tự FL FR RL RR, X về trước, Y trái, Z lên. D = 0,097 m, r = 0,0485 m, a = 0,108 m, b = 0,095 m, K = 0,203 m. X là bố trí con lăn theo hợp đồng, chưa đo hướng từng roller hay bán kính lăn dưới tải. Quãng đường giả định trên tick là πD/937,2 = 0,000325154169 m. 11 × 4 × 21,3 là phép tính danh định. Không dùng để suy ra số vòng chuẩn.

## Oracle và đơn vị

Tại tâm (xᵢ,yᵢ) của từng bánh, vận tốc thân chiếu trên hướng [1,sᵢ] với s = [−1,+1,+1,−1] cho hàng Jacobian [1,sᵢ,sᵢxᵢ−yᵢ]. Vì vậy chiều dương của ba trục có các dấu ++++, −++− và −+−+. Đổi chiều đảo cả hàng dấu. STM32 Core/Src/mecanum_kinematics.c:45 lấy nửa tổng. Chia vận tốc tiếp tuyến m/s cho πD/CPR thu tick/s, giới hạn bằng cùng một hệ số. RPM × CPR/60 cho tick/s. Vận tốc góc bánh rad/s nhân r mới ra m/s.

Gọi u là các vận tốc tiếp tuyến đã chuẩn hóa dấu. FK có vx = Σu/4, vy = (−FL+FR+RL−RR)/4 và wz = (−FL+FR−RL+RR)/(4K). Dùng cùng phép biến đổi cho gia số quãng đường. Bridge wheel_odometry.py:37–93 dùng delta tick có dấu một lần và dt MCU theo µs. Encoder gửi số đếm tích lũy gốc. PID có đường phản hồi dấu riêng. Tích phân SE(2) dùng sinθ/θ và (1−cosθ)/θ, khai triển gần 0, xoay sang odom rồi wrap yaw. bridge_node.py:201–202 dùng z=sin(yaw/2), w=cos(yaw/2). Chia đôi trong quaternion là đúng. Mất liên tục, boot/epoch mới, sequence nhảy, MCU time không tăng hoặc stamp ROS lùi làm mất khoảng tích phân qua biên. Stamp ROS bằng nhau chưa bị loại ở hàm này.

EKF đã lưu sử dụng 2D, world odom, 30 Hz, timeout 0,2 s và queue 10. Wheel cung cấp vx, vy, wz, IMU chỉ cung cấp wz. Không suy ra yaw tuyệt đối được fusion. Chưa đo TF động hay giá trị hiệu lực từ node hiện tại.

## Kiểm độc lập

- Giữ kết quả CALIBRATION-02/05_encoder/oracle.txt. Sáu hướng và 500 tổ hợp seed 27, so IK C với phép chiếu và FK bản cài Pi với bình phương tối thiểu. Sai số FK lớn nhất 7,78×10⁻¹⁶ theo đơn vị từng trục.
- CALIBRATION-03/history.py đọc 10 JSON gốc của Pi, giữ hai lỗi. Tám cửa sổ có 17.494 mẫu, 17.486 khoảng liên tiếp, 2.468 khoảng đổi tick, không thấy thiếu sequence trong cửa sổ. Tất cả dt MCU 20 ms. Tái tính từ số đếm, dùng nghịch đảo giả Jacobian và tích phân trung điểm 32 đoạn trên mỗi khoảng. So với WheelOdometry từ bản sao install Pi, sai số twist tối đa 8,89×10⁻¹⁶ và pose dưới 3,26×10⁻⁹ theo từng đơn vị SI. Xem replay.csv và uart_ticks.csv. Dùng mốc thời gian MCU quy đổi làm stamp tổng hợp trong kiểm số, không đo trễ ROS. Đây là kiểm đại số có điều kiện theo cùng tham số. Log quay tay không đo chuyển động thân.
- sim_eval_wheel_odometry_emulator.py:145 tại 148fe4c4 dùng tổng nên cho nửa wz so với cùng hình học. Bản 72d70fbe:146–147 đã dùng nửa tổng. Track mô phỏng 0,22218 m tương ứng K=0,21909 m. Với cùng delta bánh, tỷ số yaw do riêng geometry là 0,203/0,21909 ≈ 0,927. Không đánh đồng với hệ số 0,5. Không thấy lỗi nửa yaw trong đường source thật đã kiểm. Chưa xác định binary nạp và yaw vật lý. Không nhân đôi yaw.
