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

## Tiếp nhận AUTO-01 và phê duyệt AUTO-02 · 19–20/12/2026

1. Workspace S2R tiếp nhận AUTO-01 PASS_OFFLINE cho hồ sơ tại `89fb270b6505949c28f9964c0191920ec5d5f9a1`. Phần chưa cấp quyền bên trên mô tả thời điểm AUTO-01.
2. Owner duyệt AUTO-02 CORRECTIVE R1 phương án A, S2R-P1 giới hạn trong 90 phút. Cho phép tối đa tám tệp thuộc bốn cặp source/test DP-01, kiểm thử offline và tối đa hai vòng sửa chung. Source và hồ sơ có audit độc lập riêng trước commit và push. Chỉ cập nhật tối đa năm hồ sơ sau khi xác minh source trên GitHub.
3. S2R-01-F03 đính chính đề xuất base trước đây theo AGENTS.md. Nhánh `s2r-auto-02-offline-gap-corrective-r1` xuất phát từ `integration/implementation` tại `3fbfb42acd79d0ab1a14f407b61734027e3b8077`. Commit AUTO-01 chỉ là parent cập nhật hồ sơ trên `sim-to-real/implementation`.
4. S2R-01-F02 sửa duy nhất `locators.PI_HOME` trong chỉ mục theo AUTO_00_REPORTED. Thư mục u6-runtime-evidence vắng mặt khi kiểm kê. EV-008 và EV-009 vẫn là thông tin kế thừa, chưa kiểm lại Pi.
5. S2R-01-F01 đính chính số RR reverse trong trao đổi thành 464,426589 permille. JSON lịch sử đã đúng. Đây là ngoại suy, chưa hiệu chuẩn.

Chưa phê duyệt AUTO-03 hoặc gói tiếp theo. Không có quyền SSH, runtime, phần cứng, ST-Link, firmware, HIL, thay production, đổi B2.3, merge hay đóng GAP/WP. Quyết định thực thi không thay cho nghiệm thu.

## DP-02 và R2 · Quyết định của Owner ngày 20/12/2026

1. Owner duyệt DP-02 chỉ để kiểm chứng offline. Workspace S2R tiếp nhận `PASS_OFFLINE` cho kiểm chứng, R1 `REVISE`, giữ nguyên nhánh R1.
2. Owner duyệt R2 theo S2R-P1 giới hạn, tổng 3.600 giây, lượt tiếp tục tối đa 3.295 giây sau 304,70 giây đã dùng, tối đa hai vòng sửa chung. Khi tiếp tục, Owner xác nhận `CHAT_FULL_PROMPT_CONFIRMED` và bỏ riêng yêu cầu hash tệp giao việc cục bộ. Các mốc Git và hash kỹ thuật giữ nguyên.
3. Nhánh `s2r-auto-02-kin-f01-corrective-r2` xuất phát từ `3fbfb42acd79d0ab1a14f407b61734027e3b8077`. Tái lập bảy tệp R1 rồi chỉ sửa mới emulator và test KIN cho F01. Owner cho phép kiểm thử offline, audit độc lập và một commit/push source khi đạt. Sau xác minh GitHub mới cập nhật bốn hồ sơ tiến độ, GAP, quyết định, bàn giao V2 và giao riêng sau audit hồ sơ đạt.
4. Quyền thực thi chưa phải nghiệm thu R2. Không duyệt merge, runtime, B2.3, SSH, phần cứng, AUTO-03, thay governance hay đóng GAP/WP.

2026-12-20T12:37:57+07:00 · ICT · Source [a3bfa8fb7a5e88950be6b866a460fafd6bb1a337](https://github.com/hazandz/mecanum_autonomy_ws/commit/a3bfa8fb7a5e88950be6b866a460fafd6bb1a337) · Tree kiểm toán `c051f19a7e7eb4556c22c4f0917f58980abc967c`

## INT-KIN-01 và TRACK-INT-KIN-01 · 20/12/2026

2026-12-20T13:27:00+07:00 · ICT · Theo quyết định trực tiếp của Owner và thông báo tiếp nhận của Workspace S2R.

1. Sau khi kiểm tra R2, Workspace đề xuất chỉ tích hợp hai tệp KIN.
2. Owner duyệt phương án A cho S2R-AUTO-02 INT-KIN-01, tối đa 30 phút. Cho phép tạo nhánh candidate, kiểm thử, kiểm toán độc lập, commit, push và fast-forward integration khi đạt.
3. CLI 2 đã giao [commit da3eea71477c463add20227cfaad63fe122b737c](https://github.com/hazandz/mecanum_autonomy_ws/commit/da3eea71477c463add20227cfaad63fe122b737c) trên nhánh candidate và integration.
4. Workspace đã đối chiếu GitHub và tiếp nhận `INTEGRATED_PASS_OFFLINE` cho INT-KIN-01. Chưa nghiệm thu runtime hoặc toàn bộ AUTO-02.
5. Owner duyệt riêng TRACK-INT-KIN-01, tối đa 15 phút, chỉ sửa Progress, GAP Register, Decisions và Workspace Handoff. Sau kiểm toán hồ sơ độc lập đạt, cho phép một commit và một lần push lên `sim-to-real/implementation`.
6. Không cấp quyền mới cho runtime, phần cứng, sửa source, B2.3, huấn luyện PPO, merge toàn R2, thay governance hay đóng GAP/WP. LiDAR, Reference, F13, Evaluation và AUTO-03 chưa được duyệt triển khai trong gói này.
