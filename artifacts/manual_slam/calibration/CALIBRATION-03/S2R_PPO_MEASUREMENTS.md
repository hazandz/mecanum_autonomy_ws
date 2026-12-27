# F07 · Giới hạn tái sử dụng dữ liệu

Hai cột cuối M01_M12_evidence.csv và gap_mapping.csv bổ sung cho bản CALIBRATION-02. Các cột trước giữ nguyên ngữ cảnh và đường dẫn tương đối từ thư mục evidence gốc CALIBRATION-02. Đối chiếu 12 nhóm và 19 GAP theo S2R 72d70fbe028f07beb6f500abf0c41e4b0e34aea5. Không thay trạng thái canonical.

- M02 và M12 chỉ có phân bố thời gian cục bộ theo từng nguồn. Xem D01B_analysis.json, F04*_analysis.json và CALIBRATION-02/04_lidar/*/timing_statistics.csv. Các mảng thống kê theo thứ tự min, median, p95, p99, max. Header age khác trễ từ thu vật lý tới tác động. Không có clock offset đồng bộ hay sequence DDS đủ để suy tỷ lệ mất tuyệt đối.
- M04 có D01B 350 ô, 11,658 Hz, no-return 2,792% sau pilot, trung vị SD 1,215 mm trên tập tia ổn định theo ngữ cảnh. D04 340 ô, 11,669 Hz, 9,574% invalid trong cảnh khác. Chưa đo bias nhiều khoảng cách, vùng mù thật, đặc tính động và biến thiên giữa môi trường. Cần giữ invalid và metadata gốc.
- M06 và M09 vẫn thiếu CPR, cực tính thực, hình học đo, footprint và vị trí cảm biến theo datum. Nominal D=97 mm, wheelbase=216 mm, track=190 mm. Profile extrinsics ghi LiDAR (−0,031765, 0, 0,14) m và IMU ở gốc, RPY 0. Không biến số trong profile thành số đo. Xem ENCODER_CALIBRATION.csv.
- M07, M08 và M11 còn thiếu xác minh độc lập dừng, identity, reset và reconnect. Tách 10 log cũ khỏi phiên A1 thất bại. Không kiểm fault injection.
- M01, M03, M05 và M10 chưa có tập đồng bộ tốc độ, gia tốc, khoảng dừng, pose, pin, tải, sàn và nhiệt. Không suy dead zone, ramp, command latency, giới hạn vận tốc hoặc slip từ nguồn thụ động.

IMU_YAW_CALIBRATION.csv dùng cho phân tích dấu và độ lặp có giới hạn. Các góc tham chiếu theo đánh dấu của Owner có bất định chưa biết. Không trộn bias tĩnh trước đây với phiên mới. Không có khoảng Domain Randomization đủ căn cứ. Không dùng các giá trị làm tham số Safety, giới hạn, nhãn huấn luyện hoặc observation mới. Bộ ứng viên CALIBRATION-02 là snapshot lịch sử, không thay thế báo cáo F01–F07.
