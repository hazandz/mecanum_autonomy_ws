# Hoàn tác nếu Owner phê duyệt riêng

Không thực hiện trong phiên. Đây là hướng dẫn cuối thay cho ghi chú trước khi áp dụng.

1. Xác minh đúng Pi, tắt các phiên sử dụng X3, không có lỗi I/O, giữ cách ly dẫn động và khóa chống launch đồng thời.
2. Kiểm file ~/ydlidar_ros2_ws/config/x3_real.yaml vẫn có SHA-256 06f7b763877ea6a9ea497f59a4304da68677ca4d551d8d734ee32c088f46d46a. Dừng nếu đã thay đổi.
3. So ~/hardware_slam_evidence/HW-SLAM-CAL-02-20261227-200054/config_apply/original.yaml với 02_backup/pi/home/hazan/ydlidar_ros2_ws/config/x3_real.yaml trên laptop. Hai bản phải có SHA-256 ec3a91fdf903d3f86641bf042be72d99a900a03a4198786e42b9c05625cbde22. Giữ bản lưu bất biến.
4. Khôi phục nguyên byte bằng một bản sao thay thế nguyên tử đúng đường dẫn, chủ sở hữu và mode 0664. Kiểm hash, parse YAML xác nhận inverted=false, reversion=false, fixed_resolution=true. Kiểm lại manifest MCU không đổi. Không tự khởi động lại.
