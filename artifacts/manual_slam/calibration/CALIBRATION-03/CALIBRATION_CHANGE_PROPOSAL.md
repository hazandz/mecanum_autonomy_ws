# F06 · Đề xuất và giới hạn thay đổi

CALIBRATION-03 không áp dụng thay đổi runtime. Không duyệt gộp những phương án dưới đây. Dữ liệu gốc và đường dẫn rollback của bản LiDAR đã lưu nằm trong CALIBRATION-02/12_final_report.

## X3 · Chỉ đề xuất đối chứng thụ động

Ở SDK 1.2.20, CYdLidar.cpp:1120–1128 chọn số điểm làm tròn chục, :764–780 có thể cắt hoặc lặp cuối khi bật fixed_resolution. Driver ROS 1.0.1 dùng ceil để ghi ô. D01B không thấy overflow với 350 ô. D02, D03, D04 có lần lượt 945, 210, 210 cảnh báo, tương ứng tổng dư 2811, 576, 587 điểm đầu vào. Không biết bao nhiêu tia hợp lệ bị mất. Không khôi phục điểm đã cắt từ LaserScan. Xem x3_grid.csv.

Bản cũ CALIBRATION-02/08_calibration_candidate/config_diff.patch dựa trên inverted=false đã hết hiệu lực. Bản đối chứng mới x3_grid_only.patch thay đúng fixed_resolution true → false, giữ inverted=true, reversion=false. Tệp gốc Pi ~/ydlidar_ros2_ws/config/x3_real.yaml có SHA-256 06f7b763877ea6a9ea497f59a4304da68677ca4d551d8d734ee32c088f46d46a. Bản sao laptop checks/x3_real.yaml cùng hash. Bản đối chứng c78f8a2b3b30e5f1e85f2fb5993c65687f60a7bce0e1b5bd2625ffc7345821f3. Đã dry-run patch, áp lên bản sao trong evidence, cmp và parse YAML. Manifest MCU không đổi.

Sau duyệt riêng chỉ chạy X3 với bản sao ngoài production. Giữ nguyên cảnh và chuẩn, đo đồng thời kích thước lưới, metadata, hướng ba vật, tỷ lệ ô invalid theo góc, tần số, checksum và thời gian. Kỳ vọng tránh cắt theo cỡ cố định. Số tia và góc thay đổi có thể phá giả định của matcher. Dừng driver và kiểm lại SHA bản gốc để hoàn tác. Không chuyển sang mapping khi chưa kiểm downstream.

## CTest · Đã xác minh cách khắc phục ngoại tuyến

CMakeLists.txt:82–86 gọi Python3_EXECUTABLE và đặt PYTHONPATH cho bridge. CALIBRATION-02 host_test.log ghi thiếu rfc8785 lúc collection. Thay tham số cấu hình CMake mặc định bằng -DPython3_EXECUTABLE="$HOME/.venvs/slam-arm-build/bin/python" trong build directory mới của evidence, giữ STM32_ARM_BUILD=OFF. Không cần diff source. Build test_communication_runtime rồi chạy ctest -V -R '^uart_session_interop$' với PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 và PYTEST_ADDOPTS="-p no:cacheprovider". Đạt 1/1 CTest và 2/2 pytest, xem interop.txt. Không gọi là 39/39 cùng lượt. Bản build gốc còn nguyên. Hoàn tác bằng cách ngừng dùng thư mục kiểm độc lập.

## Hash và watchdog · Chưa có diff hợp lệ

Giữ nguyên hardware_manifest_watchdog_bench.yaml, hai ELF và generated config. Không đổi digest hay validator để ép khớp. Xem identity.txt và FIRMWARE_IDENTITY_REPORT.md. Bản sao CALIBRATION-02/02_backup/pi/home/hazan/slam_manual_ws trên laptop có hash trong original_hashes.sha256. Cần đối chiếu image thực trước khi đề xuất firmware riêng. Nếu expiry bị vô hiệu, cần phiên bản có expiry được phê duyệt, kiểm timeout, disable cả hai nhánh và STOP trên fixture độc lập. Chưa biết image gốc thì rollback firmware chưa có căn cứ. Không flash. Không thay geometry, CPR, sign, trục, EKF hoặc SLAM để bù sai số chưa nhận dạng.

## BNO055 · Chẩn đoán dừng

D01B cho thấy Ctrl+C, context rosout invalid, rồi ROS node shutdown. Wrapper timeout nhận SIGINT, tiếp theo SIGTERM, trả −9. Mã trả này thuộc wrapper. Chưa thể quy cho một lệnh Python hay lỗi I2C. bno055.py:157–168 hủy timer và node, gọi shutdown sau khi context có thể đã tắt. Một giả thuyết là teardown hai lần. Bản sao bno055.py của CALIBRATION-02 có SHA 12853b41983af0404a73ee9158d11a555609d6eed7eeb8c6b6ad21cf1a0664cc. Chỉ nếu stack xác định lỗi ở shutdown mới xét thay rclpy.shutdown() bằng rclpy.try_shutdown() trong bản thử. Giữ nguyên bản cài, quay về executable gốc nếu kết thúc thử. Kiểm stack của PID con sau SIGINT, exit, quyền sở hữu bus và log. Chưa xác nhận nguyên nhân nên chưa đề xuất cài bản vá.

### Bổ sung sau đo F04a và F04b

Cả hai lượt có traceback đến bno055.py:168 rồi rclpy/context.py:129 và lỗi rcl_shutdown already called. Recorder kết thúc, wrapper của driver trả 1 sau SIGINT, bus đã nhả. Đã xác định lỗi gọi shutdown hai lần trong hai lượt này. Không gán nguyên nhân đó cho mọi trường hợp treo D01B.

Đề xuất bno_shutdown.patch chỉ đổi dòng 168 của module bno055/bno055.py trong bản thử cô lập. rclpy/__init__.py:57 cài trên Pi xuất try_shutdown, context.py:133 kiểm ok trước khi đóng. Kỳ vọng tránh RCLError nếu context đã đóng. Bản thử sau thay đổi có SHA-256 52d5fd2d676c37930864fe890549540918426437e822ca466a794f204a07fcf8. Đã kiểm cú pháp trong bộ nhớ. Chưa chạy bản sửa. Cần Owner duyệt trước khi dùng bản thử. Không sửa /opt/ros, không làm mất dấu lỗi khác. Kiểm SIGINT khi đứng yên, tỷ lệ mẫu và status, mã thoát, stack nếu treo, quyền sở hữu I2C. Hoàn tác bằng cách bỏ overlay thử và đối chiếu hash bản cài.

Kiểm bổ sung với drivercheck.py tách hai phương thức qua AST từ rclpy/context.py cài trên Pi, SHA-256 a33eb8a3a7bf4f43b45e7acc3d5efd85a5fbf8da7626c069494215a342df6c77. Đối tượng kiểm thử mô phỏng hai trạng thái mở và đã đóng. Bốn trường hợp đúng kỳ vọng. context_test.txt lần lượt ghi tên, trạng thái ban đầu, có kết thúc bình thường và số lần đóng thành công. Kiểm logic cục bộ, không xác nhận hành vi signal thật hoặc rclpy dưới tải.
