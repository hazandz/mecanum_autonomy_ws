# MANUAL_SLAM trong PF-02

Bốn tệp launch giữ hàm offline_description để đọc cấu trúc X3, BNO055 I²C, EKF và SLAM Toolbox. generate_launch_description từ chối trước khi tạo action. Không có lệnh khởi động thật. Tham chiếu nguồn de54a614 với tên tệp tương ứng.

- manual_slam.launch.py không khởi động UART, Joy, rearm hoặc chế độ bench. Trục lidar thuộc base_link. EKF là nguồn odom → base_link. Phải chọn duy nhất một nguồn map → odom theo mode.
- manual_slam_ydlidar_x3.launch.py yêu cầu tệp tham số driver và cổng tường minh. manual_slam_bno055_i2c.launch.py giữ giao diện /bno055/imu. Các tham số tham khảo không xác nhận thiết bị, địa chỉ, hiệu chuẩn hay extrinsic.
- manual_slam_mapping.launch.py giữ mô tả lifecycle và mapper_params_online_async.yaml để kiểm ngoại tuyến. Không cài executable điều phối. Các driver ydlidar_ros2_driver, bno055 và slam_toolbox chưa được nghiệm thu tại đây.
- slam_manual_joy.py chỉ nhắm /cmd_vel_teleop_raw. Chưa có binding cho phép chuyển sang CommandEnvelope. Không remap trực tiếp sang /cmd_vel. Cần xác nhận nút, neutral, freshness, A1, epoch, firmware, dấu encoder, E-stop, lifecycle và quyền độc lập trước mọi hoạt động thật.

Phần Nav2 có sẵn vẫn tách riêng trong launch/sim_eval_nav2_baseline_system.launch.py. Không gắn PPO hay thêm localization vào đường này.
