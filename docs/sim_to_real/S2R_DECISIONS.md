# Nhật ký quyết định S2R

[Tiến độ](S2R_PROGRESS.md) · [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json)

## Bàn giao ngày 19/12/2026

| Nguồn | Nội dung đã có hiệu lực | Giới hạn |
| --- | --- | --- |
| Owner | Thành lập Workspace S2R độc lập | V2 giữ Roadmap B và B2.3 |
| Owner | Duyệt AUTO-00, S2R-P0 | Kiểm kê chỉ đọc, quyền không chuyển tiếp |
| Workspace S2R | Tiếp nhận AUTO-00 PARTIAL | Phân biệt AUTO_00_REPORTED với dữ liệu đọc lại |
| Owner | Duyệt AUTO-01 phương án A, S2R-P1 giới hạn trong 60 phút | Clone riêng, tám hồ sơ, kiểm offline, tối đa hai vòng sửa, audit độc lập và chỉ giao nhánh S2R sau khi đạt yêu cầu |

## Xác nhận phần cứng của Owner

- Lần flash cuối chưa biết. Owner có thể cung cấp ST-Link. Việc xác minh bản nạp còn chờ quyền riêng.
- Công tắc tổng ngắt toàn bộ nguồn theo Owner. Cả hai STBY của hai TB6612FNG dùng chung PB10. Chưa có bằng chứng điện độc lập về gate, backfeed, reset, rearm, khoảng dừng hoặc cách ly Pi với nguồn dẫn động.
- X3 trên nóc hướng +X. BNO055 có +X về trước và +Y sang trái. +Z hướng lên là DERIVED_EXPECTED với hệ tay phải. Cần đo trục quang, zero, chiều quét, remap, bias, dấu gyro và pose.
- Hồ sơ nền do Owner cung cấp gồm kích thước, khối lượng, truyền động và nguồn. Giữ nhãn OWNER_REPORTED, NOMINAL và quan sát lịch sử riêng ở từng thông số. Hai giá trị CPR chưa được hiệu chuẩn.

## Chưa cấp quyền

AUTO-02 trở đi là đề xuất. Chưa cho phép sửa production hoặc governance, chạy ROS, SSH robot, đo cảm biến, truy cập MCU, cấp quyền motor, thử ngắt, HIL, merge hay đóng GAP/WP trong AUTO-01. Không ký thay Owner.
