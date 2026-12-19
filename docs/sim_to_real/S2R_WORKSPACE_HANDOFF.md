# Bàn giao kỹ thuật cho Workspace V2

[Tiến độ](S2R_PROGRESS.md) · [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json) · [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json) · [Chỉ mục bằng chứng](../../artifacts/sim_to_real/evidence_index/evidence_index_v1.json)

Mốc so sánh là integration `3fbfb42acd79d0ab1a14f407b61734027e3b8077`, manual `148fe4c4d812ee05670a15e2ed89348f5d3a86e5` và WP12 `476d114697f5f3fb034dddd48c82d9297c3888b7`. DP-01 trỏ tới cặp source và test trong [danh mục GAP](S2R_GAP_REGISTER.md). Các lựa chọn dưới đây chờ phối hợp, không thay model, contract, Gate hoặc trạng thái B2.3.

| GAP | Nguồn và giới hạn quan sát | Hệ quả có thể có | V2 cùng quyết định | S2R làm độc lập khi được duyệt |
| --- | --- | --- | --- | --- |
| GAP-GEO-001 | CFG-01 và B2 SDF, track 190 và 222,18 mm, K 203 và 219,09 mm | Cùng tốc độ bánh, yaw B2 thấp hơn 7,34% | Datum và margin | Đo M09 và so FK |
| GAP-GEO-002 | Owner 2 kg, B2 khai báo 2,6 kg, Xacro 2,95 kg có link camera | Đáp ứng và quán tính có thể lệch | Tải tham chiếu | Tách khối lượng theo link |
| GAP-LIDAR-001, GAP-LIDAR-002, GAP-TIME-001 | CFG-03/04, EV-001/005/016. Mẫu cuối 340 phần tử, nhận khoảng 11,70–11,76 Hz, tuổi stamp khoảng 86 ms. B2 500/10 Hz, Gazebo Xacro 500/6 Hz | Thay đổi phân bố feature và độ mới | Chính sách resample và clock | Đo hướng và từng tia, tách acquisition khỏi receive |
| GAP-LOC-001 | CFG-02 và sim_eval EKF. Wheel cùng vx, vy, manual thêm wz. IMU cùng wz, sim thêm yaw | Khác nguồn heading và tương quan | Chọn reference yaw và chủ TF từng mode | Đối chiếu timing và residual, chưa kết luận lỗi fusion |
| GAP-KIN-002 | EV-010/014, 937,2 danh định và khoảng 906 một bánh | Cùng count, dùng 906 tăng scale 3,44% | Chọn nguồn scale sau đo | Xác minh dấu và đo nhiều vòng |
| GAP-PHY-002 | system_contracts.yaml và profile manual. Đỉnh lý tưởng 1883,41 counts/s dưới trần 2000, FF 450,57–475,91 vượt 400 permille. KIN2 chỉ 1400 | Có thể bão hòa dù action trong hộp | Miền đo chung PPO/DWB | So từng góc với FF rồi chuẩn bị M01/M06 |
| GAP-SAFE-003, GAP-SAFE-004 | Manual bench bỏ expiry, tracking có ngoại lệ. Owner xác nhận hai STBY chung PB10 và công tắc ngắt tổng. CFG-01 yêu cầu PB10 cấp tín hiệu cho gate và E-stop thường đóng ép STBY thấp. Chưa chứng minh gate độc lập hoặc đo ngắt điện | Chưa thể suy safe stop hoặc chuyển ngoại lệ sang HIL | Ranh giới bench và production | Đối chiếu firmware, gate và M08 |
| GAP-KIN-001 | DP-01.1 đã sửa hệ số yaw trong source | Có thể lẫn kết quả dùng raw odom cũ | Phạm vi cần đánh giá lại | Truy Step07, rollback sau mẫu lỗi |
| GAP-OBS-002 | DP-01.2 có phân loại tia, chưa chứng minh binding | Vùng mù có thể vào policy | Contract theo consumer | Kiểm FULL_TURN, MEASURED, X3, đảo chiều, 0, NaN, Inf và float32 |
| GAP-OBS-001 | DP-01.3 có reference feature, chưa xác minh model | LOCAL /10 và Research /5 có thể bị dùng lẫn | Binding điểm mét với model | Lập expected độc lập, kiểm signed zero và dtype |
| GAP-EVAL-001 | DP-01.4 có xử lý attempt, thiếu sổ thực | Có thể lệch benchmark | Duyệt nguồn plan và sổ lượt | Kiểm seed trước kết quả, retry và missingness |
