# Bàn giao kỹ thuật cho Workspace V2

[Tiến độ](S2R_PROGRESS.md) · [Phân tích offline](../../artifacts/sim_to_real/measurement_summaries/offline_baseline_v1.json) · [Cấu hình](../../artifacts/sim_to_real/manifests/robot_configuration_v1.json) · [Chỉ mục bằng chứng](../../artifacts/sim_to_real/evidence_index/evidence_index_v1.json)

Mốc so sánh là integration `3fbfb42acd79d0ab1a14f407b61734027e3b8077`, manual `148fe4c4d812ee05670a15e2ed89348f5d3a86e5` và WP12 `476d114697f5f3fb034dddd48c82d9297c3888b7`. DP-01 trỏ tới cặp source và test trong [danh mục GAP](S2R_GAP_REGISTER.md). Các lựa chọn dưới đây chờ phối hợp, không thay model, contract, Gate hoặc trạng thái B2.3.

## Đối chiếu với V2 và candidate nhóm A

Source `ad348a3174a2cab6189bcfce4360f1e590e67585` · tree `ed918972ddbd578fe094e99c286f78967ee6ff60` · audit độc lập `PASS_OFFLINE` · 107/107 ca trên bốn tệp test. Nhánh `s2r-auto-02-offline-gap-corrective-r1` chưa tích hợp. Các tác động dưới đây cần đối soát trước khi dùng. Không tự đồng bộ sang B2.3.

**MEDIUM · DP-02.** Với biên mở, 111 tia, góc đầu −3.1109304640277307 rad, bước 0.05660427303765393 rad, góc đầu ngược 3.115539570114202 rad, hai tâm suy ra lệch khoảng 2,50 × 10⁻¹⁶ rad dù phép tính binary64 tuần tự đảo được. Khi tia số 1 là 0,2 m và các tia khác 4 m, xuôi bị bác vì mơ hồ, ngược nhận ở sector 1. Cần quy định cách diễn giải metadata, không mặc định hai hình học này tương đương. Chưa xác minh cách truyền của X3 hoặc Gazebo.

| GAP | Nguồn và giới hạn quan sát | Hệ quả có thể có | V2 cùng quyết định | S2R làm độc lập khi được duyệt |
| --- | --- | --- | --- | --- |
| GAP-GEO-001 | CFG-01 và B2 SDF, track 190 và 222,18 mm, K 203 và 219,09 mm | Cùng tốc độ bánh, yaw B2 thấp hơn 7,34% | Datum và margin | Đo M09 và so FK |
| GAP-GEO-002 | Owner 2 kg, B2 khai báo 2,6 kg, Xacro 2,95 kg có link camera | Đáp ứng và quán tính có thể lệch | Tải tham chiếu | Tách khối lượng theo link |
| GAP-LIDAR-001, GAP-LIDAR-002, GAP-TIME-001 | CFG-03/04, EV-001/005/016. Mẫu cuối 340 phần tử, nhận khoảng 11,70–11,76 Hz, tuổi stamp khoảng 86 ms. B2 500/10 Hz, Gazebo Xacro 500/6 Hz | Thay đổi phân bố feature và độ mới | Chính sách resample và clock | Đo hướng và từng tia, tách acquisition khỏi receive |
| GAP-LOC-001 | CFG-02 và sim_eval EKF. Wheel cùng vx, vy, manual thêm wz. IMU cùng wz, sim thêm yaw | Khác nguồn heading và tương quan | Chọn reference yaw và chủ TF từng mode | Đối chiếu timing và residual, chưa kết luận lỗi fusion |
| GAP-KIN-002 | EV-010/014, 937,2 danh định và khoảng 906 một bánh | Cùng count, dùng 906 tăng scale 3,44% | Chọn nguồn scale sau đo | Xác minh dấu và đo nhiều vòng |
| GAP-PHY-002 | system_contracts.yaml và profile manual. Đỉnh lý tưởng 1883,41 counts/s dưới trần 2000, FF 450,57–475,91 vượt 400 permille. KIN2 chỉ 1400 | Có thể bão hòa dù action trong hộp | Miền đo chung PPO/DWB | So từng góc với FF rồi chuẩn bị M01/M06 |
| GAP-SAFE-003, GAP-SAFE-004 | Manual bench bỏ expiry, tracking có ngoại lệ. Owner xác nhận hai STBY chung PB10 và công tắc ngắt tổng. CFG-01 yêu cầu PB10 cấp tín hiệu cho gate và E-stop thường đóng ép STBY thấp. Chưa chứng minh gate độc lập hoặc đo ngắt điện | Chưa thể suy safe stop hoặc chuyển ngoại lệ sang HIL | Ranh giới bench và production | Đối chiếu firmware, gate và M08 |
| GAP-KIN-001 | K-1 · Sau lỗi, mốc tin cậy còn để phát hiện rollback. Ba mẫu phiên mới cho x bằng 0, 0 và 0,01 m | Đổi thời điểm có raw odom. EKF sim chỉ chọn vx và vy từ bánh | Xác định cấu hình và kết quả Step07 cần đối soát | Xác định phiên bản đã cài và lượt dùng raw odom |
| GAP-OBS-002 | L-1 đến L-3 · Bác xung đột sector MEASURED. FULL_TURN giữ nguyên. Safety, Research và lidar.py còn logic riêng | Toàn +Inf và vùng mù có thể được xử lý khác nhau | DP-02 về float32, đầu mút, chiều quét và ràng buộc consumer | Mở rộng đối chứng từ metadata được phép đọc |
| GAP-OBS-001 | O-1/O-2 · Chỉ thêm test. Cùng khai sai scale vẫn có thể qua kiểm tra. Dấu zero thay một byte trong ví dụ 81D | Có thể trộn LOCAL /10 và Research /5 hoặc chia hai lần | Chốt nguồn điểm mét, model, normalizer và Hybrid trước binding | Đối chiếu schema và snapshot tổng hợp |
| GAP-EVAL-001 | E-1/E-2 · Bác thiếu seed hoặc khác tập ô trước khi duyệt lượt. Không chứng minh đủ lượt bằng thống kê trên tập con | Có thể lệch so sánh PPO/DWB nếu thiếu lượt lỗi | Xác định nguồn phê duyệt, clock và sổ attempt độc lập | Kiểm thêm missingness và retry bằng dữ liệu tổng hợp |
