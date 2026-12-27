# F01 · STM32, cấu hình và dừng

**Firmware đang nạp — UNKNOWN. POWERED_MOTION_BLOCKED.** Phân biệt dấu vết build với nhận dạng firmware trong flash.

| Nguồn | Điều quan sát được | Giới hạn |
|---|---|---|
| Laptop | Nhánh slam-real-manual-test, 148fe4c4d812ee05670a15e2ed89348f5d3a86e5 và thay đổi cục bộ. main.c, control_safety_runtime.c, command_watchdog.c, encoder.c, telemetry.c và slam_manual_slam_profile.c | Không có chuỗi chứng thực build → flash |
| Pi | Script slam-hardware trỏ profile watchdog. SHA-256 file d5dd706c…, digest f8b8c4f6… | Đây là tham chiếu trên đĩa. Không khởi chạy hardware |
| ELF ARM | stm32_uart_runtime.elf và stm32_uart_runtime_bench.elf khác byte. Cùng symbol 32 byte tại offset file 0xd0a4 và 0x82f8 tương ứng, digest c0e4941d… giống hardware_manifest_slam_manual_bench.yaml | Không khớp profile watchdog. Không thấy GNU build ID qua readelf -n. Có hàm watchdog trong ELF không chứng minh expiry được bật |
| Log Pi | 13/11 boot 24 epoch 10 chấp nhận c0e4941d…, 15/11 boot 48 epoch 11 chấp nhận f8b8c4f6…, 499 telemetry sequence 0–498. Hai phiên 11/11 lỗi COBS và telemetry tiền CONFIG cũng được giữ | Bằng chứng cũ. Không gán boot của log cho phiên hiện tại |

Xem identity.txt và elf.py. Tính SHA-256 trên byte file riêng với digest của domain mecanum_hardware_config_hash/v1 nối NUL rồi JCS UTF-8. Đọc địa chỉ theo bảng symbol và section ELF, kiểm lại bằng readelf. Không dùng tên file hoặc mtime để xác nhận firmware. UART v1 không trả về SHA của toàn bộ chương trình. Cần hồ sơ flash truy xuất được hoặc đợt đọc riêng được duyệt với phần cứng cô lập, so bytes chương trình ở vùng load với bản build có provenance. Dừng nếu không cho đọc, không mở khóa, không erase, không ghi. Không dùng cấu hình khớp làm bằng chứng thay cho build.

## Giao thức và đường đếm

UART 115200 8N1, COBS, CRC16 CCITT-FALSE, v1, CONFIG_REQUEST/STATUS với seq, reset_epoch và digest. TELEMETRY mang boot ID, reset_epoch, sequence, thời gian MCU µs, bốn counter signed int64, trạng thái phụ và fault. estop_aux 2 là UNKNOWN. Chỉ được quan sát A1 khi MCU vừa boot chưa CONFIG. Một CONFIG làm thay đổi trạng thái phiên. Không mở reader thứ hai. SerialTransport độc quyền, không reconnect tự động trong run_bench.

TIM2/5/1/4 tương ứng FL/FR/RL/RR. Encoder mode TI12, rộng 32/32/16/16, lấy mẫu 1 ms, mở rộng modulo và loại đúng nửa dải hoặc tràn. Telemetry và PID 20 ms, điều phối safety 5 ms theo source. Feedback tốc độ tick/s. Manifest đặt x4 và 937,2 tick/vòng, tỉ số truyền 21,3 và đầu ra 1:1 ở drive_ratios, trường counts_per_channel và gear_ratio trong encoders vẫn TBD_MEASURED. Encoder sign +1 cả bốn ở mức OWNER_REPORTED. Motor sign TBD_MEASURED. Cực tính GPIO không xác minh được chiều vật lý. Log 11/11 có hai lượt FR đứng nguyên khi các kênh khác đổi, lượt 18:07:14 FR tăng 1583. Phù hợp ghi chú cũ về kết nối, chưa biết số vòng và quan hệ thời gian với thao tác từng bánh.

## Watchdog và STOP

main.c:522–525 chỉ bật expiry khi MECANUM_MANUAL_SLAM_PROFILE_VALID bằng 0. Header sinh offline theo manifest watchdog cho giá trị 1. control_safety_runtime.c:55 bỏ kiểm expiry khi cờ tắt. Ngưỡng 200 ms trong command_watchdog.c vẫn loại ứng viên quá tuổi. Khi expiry được bật và hết hạn, đường xử lý yêu cầu SAFE_STOP và disable logic. Không được suy ra xe sẽ dừng khi mất lệnh ở profile bench. slam_manual_slam_profile.c:47 đặt tracking_guard_faults_nonfatal, bit 16384 có thể chỉ báo tracking. Harness CONFIG-only từ chối mọi fault khác 0.

ACR MANUAL_SLAM là ngoại lệ bench có giới hạn, không thay thế yêu cầu dừng độc lập. Manifest mô tả E-stop NC và PB10 tới hai TB6612, chưa đo hai nhánh, backfeed hoặc dừng thực. Không kết luận từ heartbeat, mất SSH hay disarm. Giữ nguyên STOP 0,92 m nếu đang áp dụng. Chưa xác minh STOP này trong đường chạy. Nếu xác nhận firmware nạp tắt expiry cần FIRMWARE_CHANGE_REQUIRED trước khi xét động lực. Không thử lỗi trên sàn.

## F02 · Phiên 27/12/2026

Owner xác nhận điều kiện A1 và cách ly. Gói 509dbcd1… đã tiêu thụ một lần. Trong quan sát trước CONFIG, bộ giải mã nhận 73 byte, một khung hợp lệ loại TELEMETRY. Dừng với preconfig_telemetry_received sau khoảng 49 ms. Không có lần ghi, không gửi CONFIG hoặc COMMAND. Tệp F02_session.json chứa hash yêu cầu tính từ manifest trên Pi. boot_id, epoch và config_status đều null. Số 2026122703 là epoch dự định gửi. Không suy ra boot, epoch hoặc firmware từ các trường đầu vào.

Điều quan sát mâu thuẫn với giả định boot sạch theo A1 của WP07_PI5_STM32_UART_RUNTIME_CLOSURE_L2. Có thể còn phiên CONFIG trước, dữ liệu tồn đọng hoặc firmware khác. Không có log reset độc lập để phân biệt. Không bỏ kiểm A1, không chạy lại và không dùng delta qua biên. Không có counter hợp lệ. Muốn đo ở đợt khác cần xác minh độc lập nguồn logic và mốc boot chưa CONFIG, cô lập cả hai driver, khóa UART và duyệt packet mới. Chỉ sau khi chấp nhận handshake và có baseline tĩnh mới quay bánh đã đánh dấu, 5 vòng thuận, 5 vòng nghịch, từng bánh FL FR RL RR, ba lượt mỗi chiều. Tính |Δtick|/số vòng, lưu bốn kênh kể cả kênh đứng yên, kiểm dấu, độ phân tán và bất định căn mốc. Loại sai kênh, gián đoạn, fault, đổi boot hoặc epoch.
