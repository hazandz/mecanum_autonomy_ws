# Ma trận đo M01–M12

[Tiến độ](S2R_PROGRESS.md) · [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json) · [Chỉ mục bằng chứng](../../artifacts/sim_to_real/evidence_index/evidence_index_v1.json) · [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json)

**0/12 được công nhận VALID.** PENDING là chưa nghiệm thu. Các phép đo mới đều cần phê duyệt riêng. Không có ngưỡng mới trong hồ sơ này.

Cho từng dòng, phiên bản tham chiếu là integration `3fbfb42acd79d0ab1a14f407b61734027e3b8077` cho mô hình, manual `148fe4c4d812ee05670a15e2ed89348f5d3a86e5` cho bench, KIN2 `515e4256f39340fa0de174e9bde01018dac81449` kèm provenance EV-014 cho thí nghiệm. Xem Git objects theo EV trong chỉ mục. Đây là nguồn đối chiếu. Firmware hiện tại của cả 12 nhóm là CURRENT_MCU_IDENTITY_UNVERIFIED. Cấu hình đang chạy là ACTIVE_CONFIGURATION_UNKNOWN. Độ không đảm bảo của phép đo thực còn thiếu cho mọi nhóm, kể cả khi đã tính được thống kê lịch sử.

Điều kiện sử dụng chung là nhận dạng nguồn, bản nạp khi liên quan, cấu hình, epoch, raw bất biến, chuẩn độc lập và độ không đảm bảo theo tiêu chí đã duyệt. Thiếu một mắt xích hoặc thay đổi cấu hình liên quan thì dừng dùng để nghiệm thu, giữ nguyên bằng chứng gốc. EV là dữ liệu cũ, Owner là thông tin cấu hình. Phân tích lại offline chỉ dùng trong phạm vi đã nêu. Quyền tương lai phân biệt đo thụ động, tĩnh, điện, bench, động và phối hợp V2.

| ID | Trạng thái | Mục đích | Phụ thuộc | Cấu hình | Đơn vị | Đầu vào và kết quả lịch sử |
| --- | --- | --- | --- | --- | --- | --- |
| M01 | PENDING | Miền tốc độ và gia tốc thực tế | M08, M07, M11, M09, nguồn và dấu bánh | CFG-01, KIN2 | m/s, rad/s, m/s², rad/s², counts/s | EV-010, EV-014 chỉ có ba hướng và tổng GDB |
| M02 | PENDING | Độ trễ và jitter xuyên chuỗi | M12, marker chung | CFG-01…04, V2 | ms, ppm | EV-001, EV-005, EV-016 có tuổi stamp và offset ngắn |
| M03 | PENDING | Quãng đường dừng và vùng quét theo hướng | M01, M02, M07, M08, M09, M10, M11 | Bao xe, CFG-01 | m, rad, s | Chưa có chuẩn dừng |
| M04 | PENDING | LiDAR | M09, M12, vật chuẩn | CFG-03, CFG-04 | m, rad, Hz, %, ms | EV-001, EV-005 có 340 phần tử ở mẫu cuối và thống kê thời gian |
| M05 | PENDING | Độ chính xác định vị | M04, M06, M09, M12 | CFG-02, TF và map hash | m, rad, s, % | EV-015 có hai cặp map trên laptop |
| M06 | PENDING | Đáp ứng bánh và độ trượt | M08, M07, M11, M09 và dấu | KIN2, EV-011 | counts/s, permille, s, m/s, rad/s | EV-010…014, 124 RUN mỗi KIN2, bám bánh có thể tính lại |
| M07 | PENDING | Watchdog và safe stop | M08, firmware và fixture xác định | CFG-01, manual | ms, m, trạng thái | Source bench vô hiệu expiry, EV-017 chỉ U6 |
| M08 | PENDING | Ngắt vật lý độc lập | Sơ đồ và đường năng lượng | PB10, CFG-01 | V, A, ms, m | Owner xác nhận công tắc tổng và STBY chung |
| M09 | PENDING | Hình học, cảm biến và khối lượng | Datum và tải xác định | CFG-01, CFG-03, geometry | m, mm, kg, rad, kg·m² | Owner báo track 190 mm, B2 khai báo 222,18 mm |
| M10 | PENDING | Tải, pin, sàn và nhiệt | BOM, rating, M08, M07, đo điện | Nguồn và driver Owner | V, A, °C, kg, % | Chỉ có thông số Owner |
| M11 | PENDING | Heartbeat, reset, reconnect và restart | M08, clock, fixture, transport | CFG-01, uart | ms, số gói, trạng thái | EV-008 kế thừa, EV-017 có artifact U6 |
| M12 | PENDING | TF và căn chỉnh thời gian | M09, hướng sensor, clock | CFG-02…04 | ms, ppm, m, rad | EV-001, EV-005, EV-016 có tuổi stamp, clock và pose cấu hình |

## Thiết kế phép đo sau khi có quyền

| Số | Phương pháp và điều kiện | Chuẩn ngoài | Thiếu và điều kiện loại | Quyền cần xin | Bước tiếp |
| --- | --- | --- | --- | --- | --- |
| 01 | Đồng bộ pose ngoài và telemetry để đo bám, gia tốc, saturation | Camera chuẩn và mốc thời gian | Thiếu chuẩn pose và miền tải. Hủy nếu mất mốc hoặc đổi tải. | Động, V2 | Chốt miền thử chung. |
| 02 | Ghép acquisition, header, nhận và xử lý qua sensor, TF, EKF, observation, inference, Safety, UART, MCU, PWM, encoder | Clock tham chiếu và logic analyzer | Thiếu marker xuyên tầng. Hủy khi nhảy epoch hoặc thiếu mốc. | Thụ động, bench, V2 | Lập bảng nguồn clock. |
| 03 | Đo pose từ lúc phát sinh sự kiện đến khi dừng trong vùng thử riêng, không cộng lại trễ đã gồm | Camera chuẩn, mốc ngoài | Thiếu quỹ đạo từng hướng. Hủy khi mất chuẩn hoặc đổi sàn. | Động riêng | Định nghĩa mốc đầu và cuối. |
| 04 | Thu full ranges kể cả Inf, NaN, zero. So bias, FOV, nhiễu, dropout, vùng mù, vật hẹp | Bia bất đối xứng, thước và góc chuẩn | Thiếu từng tia. Hủy khi đổi hướng lắp hoặc thiếu metadata góc. | Thụ động | Định vị bia trước, trái, phải. |
| 05 | So pose và covariance theo thời gian với chuẩn ngoài độc lập với AMCL | Hệ đo pose đã hiệu chuẩn | Thiếu ground truth. Hủy nếu đổi map hoặc mất đồng bộ. | Động, V2 | Gắn map với trajectory và profile. |
| 06 | Tách ramp, dead zone, coupling, bám bánh và trượt thân | Tachometer, camera chuẩn | Thiếu pose và tải đồng bộ. Hủy nếu lẫn phiên bản hoặc cộng delta thưa. | Bench, động | Khớp schema PID với từng build. |
| 07 | Kiểm tuổi lệnh và dừng, lệnh sai không refresh, mất lệnh không tự chạy lại | Đồng hồ logic và đo chuyển động ngoài | Thiếu ảnh nạp và stop trace. Hủy nếu đổi profile hoặc thiếu tín hiệu độc lập. | Bench riêng, động riêng | Rà contract trước mọi thử lỗi. |
| 08 | Xác minh hai đường driver, backfeed, reset, rearm và dừng | Đo điện độc lập, camera | Thiếu sơ đồ và đo cả hai nhánh. LED hoặc software riêng lẻ không đủ. | Điện riêng, bench, động riêng | Đối chiếu mạch gate và nguồn. |
| 09 | Đo tâm bánh, D, chassis, roller, lắp sensor, khối lượng, trọng tâm, quán tính. So footprint và collision | Thước, cân và fixture quán tính | Thiếu độ không đảm bảo. Hủy khi đổi datum, bánh, tải hoặc gá. | Đo tĩnh | Lập sơ đồ datum. |
| 10 | Ghi chuỗi điện, nhiệt, SOC, tải, sàn, giữ undervoltage và lượt lỗi | Đo dòng, áp, nhiệt và cân | Thiếu tải đồng bộ. Loại khỏi so sánh nếu mất metadata, vẫn giữ raw. | Điện riêng, bench, động | Đối chiếu BOM với rating. |
| 11 | Ghép boot, epoch và sequence. Kiểm baseline encoder mới, không dùng lệnh cũ, không tự rearm | Logic analyzer và trace có timestamp | Thiếu raw restart liên kết firmware. Hủy khi thiếu biên epoch. | Bench riêng | Lập bảng chuyển trạng thái. |
| 12 | Đối chiếu một authority mỗi edge, dấu và thời điểm gốc, không ghi đè stamp | Bia chuẩn và marker đồng bộ | Thiếu quan hệ clock dài hạn. Hủy khi mất timestamp hoặc trùng authority. | Thụ động, V2 | Đối chiếu cây TF và clock. |
