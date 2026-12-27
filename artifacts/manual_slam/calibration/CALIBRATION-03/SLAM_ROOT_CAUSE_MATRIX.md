# F05 · Giả thuyết về SLAM

Đánh giá từng hiện tượng trong phạm vi đã đo. Chưa thu cặp map cùng điều kiện, TF và pose ngoài đồng bộ. Không gán một nguyên nhân duy nhất cho tường chồng.

| Mã | Hiện tượng | Phân loại | Đối chiếu và bước phân biệt |
|---|---|---|---|
| A | Đảo hướng trái/phải ở Pi trước relay | CONFIRMED | CALIBRATION-02 D03 chỉ hỗ trợ hậu kiểm vì trượt cửa khoảng cách. Bìa trái từ −93,13° sang +94,06° ở D04, vật phải mới −83,95°. Cờ inverted thay đổi, TF không đổi. D04 kiểm tĩnh, chưa xác định riêng cách lắp và quy ước SDK. |
| B | Sai dấu hoặc thứ tự encoder thật | BLOCKED | F02 dừng tại A1. Các counter 11/11 có biến thiên nhưng thiếu mốc đồng bộ từng bánh. |
| C | Sai CPR | BLOCKED | Chưa có số vòng độc lập. Không thay 937,2 bằng 906. |
| D | Đường kính lăn hữu hiệu | UNKNOWN | Chưa đo với tải, cần tách hiệu ứng CPR và trượt. |
| E | Hệ số quay sai một nửa trong đường wheel thật | NOT_OBSERVED_IN_TEST_SCOPE | IK C và FK bridge đúng nửa tổng trong oracle. Xác nhận lỗi ở emulator cũ. Không biết firmware nạp, không đo quay bằng bánh. |
| F | Đảo dấu yaw IMU | NOT_OBSERVED_IN_TEST_SCOPE | Z dương khi trái và âm khi phải trong F04a/b. Scale và lắp trục còn nghi vấn do góc chuẩn xấp xỉ và chuyển động ngoài Z. |
| G | TF hoặc timestamp lệch | SUSPECTED | Có extrapolation ở viewer cũ. Chưa có lookup tại scan cùng lần thu. Không suy ra lỗi TF trên Pi từ viewer. |
| H | Trượt bánh | UNKNOWN | Chưa có chuẩn thân và tốc độ dưới tải. Không suy từ xoay tay. |
| I | Lưới X3 làm thiếu dữ liệu | CONFIRMED | Có cắt điểm đầu vào khi vượt lưới cố định. Chưa biết số tia hợp lệ bị mất, ảnh hưởng SLAM hoặc loss toàn tuyến. |
| J | Scan matching không ổn định | UNKNOWN | Triệu chứng do Owner mô tả và log queue cũ chưa tách khỏi đầu vào méo, yaw và TF. Cần bag đồng thời scan, TF, odom, góc ngoài và map. |

Không có dữ liệu cho replay mapping tương đương. Replay ngoại tuyến giới hạn ở CDR cảm biến và counter UART. Không sửa SLAM Toolbox, map hay TF.
