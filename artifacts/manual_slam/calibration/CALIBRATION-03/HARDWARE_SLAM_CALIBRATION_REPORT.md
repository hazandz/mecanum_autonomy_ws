# HARDWARE-SLAM-CALIBRATION-03 · 27/12/2026

**Kết luận** — Gyro Z đúng chiều ở các lượt quay tay đã quan sát. Một vòng trái theo Owner cho +370,68° sau trừ bias. Chưa xác định được hệ số hiệu chỉnh. Không thấy lỗi nửa yaw trong công thức STM32 và bridge đã kiểm. Firmware trong flash UNKNOWN. POWERED_MOTION_BLOCKED.

**Tiến độ** — Một phiên CONFIG-only dừng trước khi ghi UART, năm lượt BNO055 gồm bốn lượt có thao tác và một timeout. Đã giữ tất cả dữ liệu, phân tích lại log Pi và kiểm tra ngoại tuyến. Owner dừng đo sau F04e. F04f chưa sử dụng. Không yêu cầu thêm thao tác ở xe trong phiên.

**Owner cần quyết định** — Ưu tiên hồ sơ nhận dạng firmware và nguồn logic để kiểm A1. Chỉ cân nhắc thử riêng bản sửa shutdown và thí nghiệm lưới X3. Chưa có căn cứ thay CPR, cực tính, hình học, scale gyro, trục IMU, EKF hoặc SLAM. Không đề xuất thử có động lực.

## 1 · Phạm vi, nguồn và tệp

AUDIT_STATIC và OFFLINE_IMPLEMENTATION ngoài production. APPROVED_RUNTIME theo từng packet có guard một lượt, xác nhận cách ly của Owner và giới hạn thời gian. Thư mục Git chỉ dành cho bàn giao. Dùng Architecture DOCX, AGENTS, Plan, Registry, Ledger, ACR MANUAL_SLAM, WP07 A1, manifest và source cài. Xem [bàn giao](../AUDIT_HANDOFF.md), [manifest](../MANIFEST.json) và [hồ sơ phiên](runtime_provenance.json). Không coi ACR bench là quyền chạy robot. Kiểm lại 716 mục của 02 và nguồn S2R, không chạy lại D01B, D04 hoặc oracle 506 ca.

## 2 · F01–F03

- [Định danh và watchdog](FIRMWARE_IDENTITY_REPORT.md). Hai ELF cùng digest c0e4941d…, khác f8b8c4f6… mà script Pi chọn. Log ngày 15/11 có lần chấp nhận f8b8c4f6… trước đây. Không xác nhận firmware đang nạp hoặc expiry bằng tên build. Source tắt kiểm expiry ở profile đã tái tạo dù có hằng 200 ms.
- [F02](F02_session.json) thất bại ở A1 sau một frame TELEMETRY trước CONFIG. 0 lần ghi UART, 0 tick hợp lệ để hiệu chuẩn, không yêu cầu quay bánh, không thử lại. Cả bốn dòng [encoder](ENCODER_CALIBRATION.csv) BLOCKED. Không định danh current boot/epoch. Không gán hash yêu cầu cho MCU.
- [F03](MECANUM_KINEMATICS_AUDIT.md). Tám cửa sổ lịch sử có 17.486 khoảng để kiểm số, chưa chứng minh đáp ứng bánh hoặc trượt. Phân biệt lỗi emulator cũ với đường thật. Test CONFIG-only 43/43. Chạy CTest số 39 riêng với interpreter đủ phụ thuộc, 2 ca interop đạt.

## 3 · F04

D01B của 02 đứng yên 120,302 s, 6.016 mẫu trên imu. Gyro Z trung bình −0,00020815 rad/s, SD 0,00534844 rad/s. Tích phân −1,413° theo header. Phân tích lại từ CDR, không áp bias đó cho các lần bật mới.

| Lượt | Chuẩn Owner xấp xỉ | Gyro Z thô | Sau trừ bias | Yaw quaternion | Sai lệch gyro so với mốc |
|---|---:|---:|---:|---:|---:|
| F04a | +90° | +95,58° | +95,59° | +92,46° | +5,59° |
| F04b | −90° | −96,50° | −96,46° | −93,57° | −6,46° |
| F04c | +180° | +186,74° | +186,82° | +180,87° | +6,82° |
| F04d | Chưa kịp thao tác | −0,57° | Loại | −0,31° | INVALID_TIMEOUT |
| F04e | +360° | +370,56° | +370,68° | +358,99° | +10,68° |

Owner xác nhận quay đi và trở về mốc, tới hướng đối diện, không kịp thực hiện F04d và đủ một vòng F04e. Không có thước góc ghi số, sai số căn mốc chưa biết. Mỗi góc có một lượt dùng được theo chiều tương ứng. Không có SD lặp cùng điều kiện. Tổng F04a+b là −0,873° sau hiệu chỉnh bias, qua hai lần khởi tạo driver. Đây là tổng hai gia số, không đo drift liên tục. Tỷ số mốc/gyro ở các lượt từ 0,933 đến 0,971. F04e vượt mốc 2,97%. Chỉ dùng làm giả thuyết kiểm tra scale. Không fit từ các tỷ số đó. Dấu có bằng chứng, độ chính xác góc INCONCLUSIVE.

[CSV](IMU_YAW_CALIBRATION.csv) và đồ thị [trái 90°](F04a.png), [phải 90°](F04b.png), [trái 180°](F04c.png), [timeout](F04d.png), [một vòng](F04e.png). Tích phân hình thang trên header thực, trừ bias 150 mẫu đầu. Cửa từ mẫu vượt 0,075 rad/s đầu tiên trên bất kỳ trục nào tới mẫu cuối vượt ngưỡng, thêm 50 mẫu mỗi bên. Quaternion tính atan2 rồi unwrap, dùng cửa cùng quy tắc trên topic imu. Kiểm lại tổng bằng math.fsum từ CSV. Gyro trên hai topic dùng cùng thanh ghi nên không phải hai chuẩn độc lập. Gia tốc imu_raw gồm trọng lực, imu dùng gia tốc tuyến tính.

[Trục quay](axis.csv) theo vector riêng trội của tổng tích ngoài gyro sau trừ bias khi chuẩn vector vượt 0,1 rad/s, quy về bán cầu +Z. Lệch 3,0–7,3° so với Z. Gia tốc lúc nghỉ lệch Z khoảng 4,0–6,8°. Có thành phần ngoài Z, chưa tách nghiêng mặt sàn, tư thế tay, độ lệch gá hoặc bias. Không tự remap.

Năm bag có 10.887 imu_raw, 10.863 imu và 19 status đều sys/gyro/accel/mag 0/3/0/0. Chênh số mẫu hai topic có lệch đầu và cuối do thời điểm nhận, không gán là loss. Không thấy khoảng header >30 ms, max 23,855 ms trên imu_raw. Không thấy quaternion sai norm quá 0,001 trên imu. Không đo trễ toàn tuyến. Lưu covariance và timestamp trong CSV. Không có wheel hoặc EKF đồng thời.

## 4 · F05–F07, rủi ro và trạng thái

[Ma trận](SLAM_ROOT_CAUSE_MATRIX.md), [đề xuất](CALIBRATION_CHANGE_PROPOSAL.md) và [S2R](S2R_PPO_MEASUREMENTS.md). Cả năm lần BNO055 báo rcl_shutdown already called sau SIGINT, wrapper driver trả 1. Tách khỏi kết quả thu và timeout recorder F04d. Chưa tái hiện escalation của D01B. Sau dừng không thấy chủ cổng qua fuser hoặc công cụ đang chạy, Pi throttled=0x0, khoảng 14 MiB cho 03. Checksum từng file truyền đã kiểm trước khi đọc. X3 vẫn inverted=true, manifest Pi giữ hash. Không chạm cấu hình runtime, firmware, production, governance, safety, STOP, Joy, rearm, mapping, PPO hay các nhánh khác. Không đủ điều kiện đánh giá bản đồ sau sửa.

## PLAN_UPDATE_PROPOSAL

HARDWARE-SLAM-CALIBRATION-03 · slam-real-manual-test · base 148fe4c4d812ee05670a15e2ed89348f5d3a86e5. Commit bàn giao là commit thêm tệp này, lấy SHA bằng git log -1 --follow trên đường dẫn báo cáo tại lần bàn giao. Kiểm git diff --check trước bàn giao, SHA và remote báo riêng sau push. IMPLEMENTED_OFFLINE_ONLY cho công cụ và kiểm thuật toán. MEASURED_LIMITED cho tĩnh và quay tay. Đã có bag, đối chiếu hướng, replay và checksum. Còn thiếu boot sạch, chứng thực build, watchdog, xác minh hai nhánh ngắt, chuẩn encoder, mốc góc định lượng và TF đồng bộ. RUNTIME_NOT_APPROVED cho phiên mới. Đề xuất Workspace kiểm toán độc lập, không sửa Ledger, không nâng GAP hoặc nghiệm thu.
