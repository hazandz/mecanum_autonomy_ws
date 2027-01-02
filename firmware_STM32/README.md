# Firmware STM32F411

Dùng CMake theo README gốc. Target host bao gồm codec, encoder, telemetry, watchdog, phiên, PID, động học và liên thông Python/C với HAL giả. Target ARM chỉ biên dịch. Không có bước nạp flash. Makefile cũ không phải công thức build cho candidate.

Nguồn WP07 dùng giao thức v0001, boot ID, reset epoch, sequence, CRC và watchdog. Snapshot control_safety_runtime giữ motor_enabled=false. Hai đơn vị dịch của 99b6d344 được biên dịch cùng target, không nối vào motor. Giữ FL/FR/RL/RR có dấu, đơn vị tick/s, dt giây, giới hạn tích phân, chống bão hòa và hàm động học gốc. Không đưa cấu hình bench PID4 hay nhánh tắt watchdog vào firmware.

Test/wp07/hardware_manifest.yaml là fixture nguyên byte của e5aea0fe. Header và JSON cùng sinh từ hash miền v1 và RFC8785. Dấu encoder chưa xác định. Không dùng fixture để cấp quyền hoặc điền giá trị cho artifacts/hardware. U6 CLOSED chỉ là lịch sử telemetry.
