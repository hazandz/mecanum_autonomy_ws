# Chỉ là đề xuất đo đối chứng, chưa duyệt và chưa áp dụng

Trong 945 scan D02 có 945 cảnh báo đầu vào vượt lưới 340. SDK chọn cỡ lưới theo trung bình vài vòng lúc khởi động và làm tròn chục khi single channel (CYdLidar.cpp:1120–1128). Có bằng chứng nhánh cắt điểm hoạt động, chưa chứng minh nguyên nhân chồng tường.

Bản gốc trên Pi ~/ydlidar_ros2_ws/config/x3_real.yaml sao lưu ở 02_backup/pi/home/hazan/ydlidar_ros2_ws/config/x3_real.yaml, SHA-256 ec3a91fdf903d3f86641bf042be72d99a900a03a4198786e42b9c05625cbde22. Bản x3_diagnostic_only.yaml SHA-256 e84b1ac229aeb0d0c215f5c80d5efccad5c65e51d982ce1b02aa1c96040baf68 chỉ đổi fixed_resolution từ true sang false. probe.py xác minh đúng một khóa đổi kiểu bool cùng điều kiện nguồn. Dữ liệu gốc không thể phục dựng các điểm SDK đã cắt.

Kỳ vọng bỏ nhánh cắt/lặp theo lưới, nhưng có thể làm số ô và góc từng tia thay đổi theo từng scan. Có rủi ro vi phạm giả định downstream, đặc biệt matcher và tiền xử lý. Chưa chạy với candidate, không đề nghị dùng cho mapping. Chỉ sau duyệt riêng mới dùng bản sao trong packet sensor-only, ghi CDR, số tia, no-return, cảnh báo và độ phân tán theo góc trong cùng cảnh. Không sửa bản cài, không thay watchdog, giới hạn, hash manifest MCU, reversion hoặc inverted. Phải định danh lại cấu hình X3. Xem rollback.md. Không dùng cho điều khiển hoặc PPO.
