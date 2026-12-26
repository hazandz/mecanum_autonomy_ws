# Rủi ro còn lại và mức sẵn sàng · 26/12/2026

Phạm vi đọc tĩnh. Số liệu dưới đây lấy từ bằng chứng đã khóa. Không mô phỏng lại. Ký hiệu và đường dẫn theo INTEGRATION_DESIGN.md và sources.sha256.

## Guard đang kiểm điều gì

44/clearance.py 4–60, design.md 10–21 và 18-R1/round1/proxy.py 14–17,56–77. Mỗi quyết định dùng chính previous issued x[78:81] nhân V. Với từng target, 10 bước 0,01 s tiến tới target theo giới hạn thay đổi mỗi trục (0,005 m/s, 0,005 m/s, 0,01 rad/s), rồi 50 bước hướng về zero. Tích phân vận tốc trung bình và yaw giữa bước thành q. Theo trục e_j tại −178°+5j, lấy phần tiếp cận lớn nhất không âm của q·e_j + 0,035‖q‖. Lấy min trên các tia đại diện của 8x[j] trừ phần này, trừ 0,23 m bán kính, 0,0071 m dự phòng hình học và 0,000001 m số học, chặn trên 0,135 m. Dự phòng hình học cũ dùng lập luận đĩa 5 mm trong hộp tĩnh hai chiều ≥0,19 m hoặc tường phẳng.

Giữ h nếu cận ≥0,100 m. Nếu không đạt và h khác zero, xét thêm 9 cặp quanh lệnh cũ chuẩn hóa với độ lệch x ∈ {−0,2 | 0 | +0,2}, y ∈ {−0,25 | 0 | +0,25} và yaw của h, clip từng trục, cộng phương án zero. Xếp theo sai khác XY vật lý bình phương nhỏ nhất, cận cao hơn, rồi chỉ số. Nếu toàn bộ trượt, chọn zero và ghi no_feasible. Khi h đã zero chỉ có phương án đó, kể cả lúc chốt. Vì vậy “không khả thi” chỉ nói về tập lựa chọn thực sự được xét. Mục tiêu zero vẫn phải qua ramp R1. Không đồng nghĩa đã dừng hoặc dự báo đạt ngưỡng.

## Sự kiện cũ đã đối chiếu

C46/forensic.json.events, result.json.historical và C45-R1/interventions.json, pairs.json.new. crosscheck.json.history lần lượt ghi ID, tick, pha, mode, quyết định trước, cận tốt nhất, cận chọn, khe thực trong đoạn (m), tick phục hồi hoặc null.

| ID | Tick và pha | Thiếu cận tốt nhất (mm) | Khe min cả lượt (mm) | Nhận xét |
|---|---|---:|---:|---|
|00_00_ref|1330,1340,1350 approach, 1360 stop, 1370…1410 mỗi 10 tick latched|0,530 đầu, 0,791 tám lần tiếp|104,898|1320 divert đạt 100,095 mm, ngay sau đó blocked. Ba blocked, sáu latch_blocked. Không thấy phục hồi trước terminal.|
|06_00_ref|1320 stop|0,885|105,572|1310 pass đạt 100,773 mm, tiếp theo latch_blocked, phục hồi 1330.|
|06_00_yaw|1310 approach|0,077|105,884|1300 pass đạt 100,644 mm, tiếp theo blocked, phục hồi 1320. Cận chọn 99,330 mm khác cận tốt nhất 99,923 mm.|

Cả 11 đều chọn zero, không có vi phạm khe thực 100 mm trong ba lượt. Kết quả đó bác suy luận “đã có cận đạt thì quyết định sau luôn có cận đạt” cho cách xét hiện tại. Nó không chứng minh không có chuyển động hợp lệ trong không gian liên tục, không chứng minh va chạm và không bảo đảm fallback luôn dừng kịp. Thiếu cận cũng không phải lỗi hạ tầng tự động trong phép chấm C46.

C46/issues.json và audit_events.json có 21 divert trong G4_00/02/04/06/08, lần lượt 6/7/4/2/2. Cả nhóm kết hợp thay pose, hộp và nhiễu nên không tách được nguyên nhân. Không có blocked. Dư dự báo nhỏ nhất **0,042751 mm** tại G4_02 tick 1160. Dư khe thực nhỏ nhất **8,503170 mm** tại G4_04. Hai cực trị khác lượt, không lấy hiệu làm sai số mô hình hay dự phòng cho 3D. Một dự báo 0,60 s với phanh giả định từ tick 11 không xác nhận chuỗi quyết định mới, scan mới và trạng thái thực luôn quay về tập còn đường phanh.

## Những khác biệt phải định lượng

| Yếu tố | Bằng chứng hiện có và hệ quả | Điều còn thiếu |
|---|---|---|
|Hình chiếu thân|model.sdf 4–23, thân hộp 0,40 × 0,28 × 0,10 m, bốn bánh cố định có collision riêng. Bán kính tới góc riêng thân √(0,20²+0,14²)≈244,13 mm đã lớn hơn 230 mm. system_contracts.yaml 36–47 dùng bounding radius 350 mm, margin 50 mm, reserve 20 mm cho bài toán dừng.|Bản kê tất cả collision, hình chiếu quét theo yaw, z, nghiêng và contact từng physics step. Bán kính cấu hình không thay thế phép đo khe trên đường. Không dùng 50 mm margin làm ngưỡng clearance mới.|
|LiDAR và TF|Tâm tia B2 lệch x −31,765 mm, z +140 mm so với base_link, 500 tia. C 763–781 bin ở lidar_frame, riêng clearance mới dùng điểm chuyển về thân. Hệ số 0,035 gần sin 2° của lưới cũ, trong khi bin liên tục rộng 5° tính từ mép trái tới trục +2° còn gần 3° phía phải.|Phải ràng buộc sai số góc, extrinsic, dt quét, jitter, nguồn frame và đo vật cản thấp/cao, khuất, mảnh, xuyên mặt phẳng, động. Không chuyển chứng minh hình học 360 tia sang 500 tia bằng đổi shape.|
|Dừng độc lập|S 1425–1447 dừng nếu có điểm hữu hạn sau TF cách tâm ≤0,92 m. Từ plan.validation, lấy khoảng cách Euclid điểm goal tới hộp bằng độ lệch ngoài từng khoảng x,y. G4 có 10 khoảng cách 0,366742–0,374242 m. Ngay trong vùng goal 150 mm, khoảng cách tới hộp gần nhất cũng ≤0,524242 m nếu giữ hình học phẳng.|Nếu có tia trả về gần điểm đó, Safety sẽ bác chuyển động. Không kết luận mọi ca kẹt khi chưa biết độ cao, phép chiếu, hướng thấy và thời điểm dừng. Cần so độ phủ và miền được phép trước ghép kịch bản. Không nới vùng dừng.|
|Động học và clock|R1 gia tốc 0,5 m/s² trên x và y, 1 rad/s² trên yaw, không có trạng thái jerk. S 1585–1603 và command_safety_core.py 273–310 có vận tốc, gia tốc trước và jerk (2,2,4). Từ nghỉ, a trước=0, dt=20 ms, riêng trục x có Δv tối đa 2·0,02²=0,0008 m/s so với trần R1 0,010 m/s trong 20 ms. S có thể hoãn qua cutoff. Backend đặt vận tốc thân, bánh cố định là mô hình thay thế.|Cần biên trễ scan→phát→áp dụng, ROS/steady, dt và mất mẫu, vận tốc thực, overshoot, phanh có jerk, trượt ngang và quay, đổi hướng, bám target và sai số odometry. Không suy năng lực phanh từ giới hạn tăng tốc. B 200–214 ghi tính toán 0,906224 m là giả thiết.|
|Tính khả thi bước sau|Guard dùng lệnh trước, không biết gia tốc nhớ của Safety, sai lệch so với tốc độ thực, override hay lệnh đã áp dụng. Chốt chỉ còn zero.|Cần miền trạng thái khởi đầu, biên sai số đo và mô hình, quét giữa tick, tập kế tiếp dưới mọi trễ cho phép, chứng cứ tồn tại hành động đạt cận ở từng trạng thái kế và phanh cuối khả thi. Chưa có. Nếu không chứng minh được thì thu hẹp claim, trình quyết định thiết kế mới. Không tự cộng margin.|

## Tách ba phép đo

* C46/protocol.md và score.py 39–57,87–90, proxy.py 163–183,206–224,313–327. Khe thật toàn đường ≥100 mm. Giữ 101 mẫu liên tiếp cách 10 ms, d thật ≤150 mm, norm issued XY ≤0,03 m/s, |issued wz| ≤0,05 rad/s, hợp lệ và không contact. Đủ 100 khoảng mới là 1 s. Chốt thành công trong bước, quét tiếp ưu tiên va chạm. Phải vào zone, không quay lại sau x vượt mép sau cộng 230 mm. Nếu goal còn đủ 250 mm theo x thì cần clean_zone theo metrics.py 5–36, tăng x và giảm d mỗi đại lượng ≥250 mm so mốc qua, rồi ở zone, không mất khe hay ra biên. G4 không áp dụng clean_zone. Giữ đúng nguồn, giới hạn và chốt.
* B 96–106,123–130, tasks/local_training_goal.py 12–18,355–404, termination/manager.py 196–220. LOCAL_TRAINING yêu cầu d oracle ≤150 mm, **tốc độ thân oracle** XY ≤0,03 m/s và |wz| ≤0,05 rad/s, đủ sức khỏe liên tục 1 s ROS, không đòi yaw cuối. Đây là phép đo khác issued. Không tự chuyển B1 thành bộ đếm 101 mẫu. Đánh giá C46 song song ngoài controller chỉ khi có chứng cứ từng mẫu và giữ riêng kết quả. Thiếu phủ không nội suy. Thứ tự collision > goal > OOB khi có valid-area > STUCK > horizon 120 s. STUCK cần 10 s phủ liên tục, độ trải và mức giảm d đều <100 mm. Horizon là truncated. C46 cutoff sau 300 quyết định nếu chưa terminal là giới hạn thu thập, không tạo terminal. Không kéo dài lượt.
* 50 mm/1 s chỉ là mục tiêu bổ sung cùng điều kiện issued. Lỗi cuối không chứng minh giữ. G2_00/04/08, G3_03/05, G4_02 vừa đủ 101 mẫu. Trong cửa sổ 50 mm, quãng dịch chuyển proxy cộng dồn 0,638–0,897 mm. Chỉ 17/40 có dãy ba lệnh thành phần bằng zero tuyệt đối liên tục ≥1 s theo cờ still độc lập của score.py. Không suy ra bất động. Nếu Owner muốn nghiên cứu đứng yên, cần định nghĩa riêng cảm biến đo chuyển động, chuẩn tọa độ, độ phân giải và sai số, dung sai tốc độ/trôi, thời điểm bắt đầu sau phanh, thời lượng ROS liên tục, kiểm tra freshness/đứt mẫu và cách xử lý khi terminal tới trước. Không mượn tiêu chí đứng yên reset, không đổi terminal. Cửa sổ không đủ chỉ ghi thiếu chứng cứ.

Kết luận về quyền và các bước bị chặn nằm trong DECISION_PACKET.md. PRODUCTION_RUNTIME_NOT_APPROVED.
