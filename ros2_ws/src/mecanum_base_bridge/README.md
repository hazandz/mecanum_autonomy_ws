# mecanum_base_bridge

PF-02 ghép phần mềm WP07 với đường nhận wheel/IMU của base. Xem hướng dẫn build và kiểm thử ở README gốc. Giao thức 0x0001 dùng COBS, CRC16-CCITT-FALSE và giới hạn 96 byte thô, 98 byte kể cả delimiter. Golden vector nằm ở docs/Pi_STM32_UART_v1_Golden_Vectors.md.

Giữ layout v1 theo docs/Pi_STM32_Interface_Contract.md. Phần mở rộng U6 được mô tả tại cùng đường dẫn trên e5aea0fe. estop_aux_active nhận 0/1/2 tương ứng INACTIVE/ACTIVE/UNKNOWN. UNKNOWN giữ telemetry hợp lệ, hạ heartbeat, không giả lập FAULT_ESTOP_ACTIVE. Transport không kiểm soát quyền cấp điện. Phiên ACTIVE của transport không chứng minh E-stop hay quyền chạy. Bộ kiểm bổ sung trong research/s2r_offline chỉ chẩn đoán.

Không đăng ký executable UART, không tự chọn thiết bị hay manifest. main của bridge và Joy bị khóa. Mọi test dùng transport giả. Wheel odometry giữ vx, vy, wz và không phát TF. Chỉ EKF có quyền odom → base_link. Cấu hình thật còn thiếu dấu encoder và các giá trị TBD_MEASURED.
