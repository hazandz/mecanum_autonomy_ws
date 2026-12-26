# PPO-C2-38 · Audit độc lập ngày 24/12/2026

**CONDITIONAL_GO cho Owner xem xét thiết kế proxy cô lập.** Cận có điều kiện đứng vững trên dữ liệu B đã khóa. Chưa có lượt B-Hybrid hay quyền triển khai. Không thấy bất đồng làm thay đổi kết luận này trong phạm vi dưới đây. Nếu kiểm tra cuối của Worker về quyền, hạn, tài nguyên hoặc bất biến thất bại, áp dụng INCONCLUSIVE.

## Mode, hồ sơ và truy vết

AUDIT_STATIC, chỉ ghi mới audit.md ngoài Git. Đọc các phần liên quan theo thứ tự Architecture DOCX, AGENTS.md, plan, registry, ledger tới ROADMAP_B_B22_CLOSED_INTEGRATED, V3, ACR ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2 và nguồn liên quan. Đọc method.md, bounds.py dạng văn bản, inputs.json, bounds.csv, summary.json, design.md, resources.txt. Đối chiếu C2-18-R1 round1/{proxy,geometry,metrics}.py, C2-35-R2 evaluate1.py, config, events, episodes, B_eval, results, báo cáo C36 và C37, audit và episodes.csv C37. Không lấy nhánh R1 thất bại của C2-35 làm cohort.

SHA-256 manifest.sha256 trước audit dae10c40a2e3c91f68185335fe18fd1bd39bad91f8fcf21db4697228f0cd9454 khớp và sha256sum -c khớp 9/9. Dùng taskset -c 0 python3 -B - qua stdin, thư viện chuẩn, băm byte 178/178 đường dẫn đúng inputs.json, kể cả B.zip. Manifest C37/C36/R2 khớp bảng lần lượt 11/19/32 mục và test.lock, run.lock R2 mỗi tệp 8 mục. Fingerprint tensor chỉ đọc từ eval_start. Không xác thực độc lập hội thoại Owner, metadata bridge, thời điểm khóa hay toàn bộ lịch sử tiêu thụ tài nguyên.

## Kiểm tra độc lập

- Lọc B theo schedule, khớp ID, thứ tự, epoch 1…80, reset, seed 3516, pose, goal, hộp, 18.016 sự kiện inference và bản ghi 21 trường. Kiểm chuỗi SHA obs/input/next toàn B. 80/80 lần đầu theo chứng nhận C37 có min trước >0,10 m và hiện tại ≤0,10 m. Khớp SHA đuôi tại n, tick đầu 10(n−1), lấy đúng issued, pose và measured từ n−1, target mô tả từ n. Không có va chạm nên vận tốc proxy bằng issued trước n. Không dựng lại estimator hay các byte đầu vào thiếu. Tính đúng của việc tái tạo đuôi và cực tiểu trước n vẫn dựa C37.
- Đọc trực tiếp _sweep, _step. Zero chọn trước decode của chính action, ba trục thân, V=(0,25 / 0,20 / 0,80), gia tốc=(0,50 / 0,50 / 1,00) theo SI. Mỗi 10 ms giảm độ lớn đúng tới zero hoặc hết bước gia tốc. Trung bình hai đầu, quay tại giữa đoạn bảo toàn chuẩn. Dư hình thang r(h−r/a)/2 đạt cực đại ah²/8. Tổng cận hai trục bao mọi hướng. Cộng trễ tăng tốc và dự phòng như method.md là bảo thủ với giả thiết số học đã nêu. Đây là tính chất riêng của ramp và đĩa proxy.
- Tự tính lại từ log cả 80×2 bộ cận, thời gian, biên, tỷ số, khoảng hở, biên sau hộp, dư lịch sử/cutoff và hai điểm loại STUCK. Tính lại min hở từng action đã lưu từ XY, tường, đầu đoạn và hình chiếu góc hộp. Sai khác tuyệt đối đối chiếu số học dưới 2×10⁻¹², không dùng dung sai để chấm. Khớp 48 nhóm thống kê summary.json từ CSV.
- Ngay quyết định, 80/80 dư dương, B_v35_o5_empty có S lớn nhất 26,710 mm, tỷ số cao nhất 56,477%, dư nhỏ nhất 20,583 mm. Biên ban đầu nhỏ nhất 37,263 mm ở B_v35_o5_bottom. Trễ 100 ms chỉ 60/80 dư dương, thấp nhất −30,836 mm ở o5_empty, S lớn nhất 79,140 mm ở o4_empty. Không kết luận thất bại cho 20 ca. Cận toàn đường thấp nhất cả hai 0,17913479359036147 m ở o4_C1_top, thấp hơn min lịch sử đúng phần đệm. Không chứng nhận guard không suy giảm từ cận này.
- Tối đa 34/54 tick tới zero, thêm 100 khoảng cho 101 mẫu liên tục rồi làm tròn lên biên 10 tick, tối đa 1,40/1,60 s. Hai điểm tiền tố chung trong mọi cửa sổ STUCK tới biên đó cách ít nhất 1,112432/1,086342 m, loại điều kiện mọi cặp <0,10 m. Kiểm thứ tự collision > goal > OOB > stuck > horizon. Giữ d thật ≤0,15 m, issued XY ≤0,03 m/s, |wz| ≤0,05 rad/s, không contact, health mặc định của proxy. Cutoff ngoài không tạo terminal. B lịch sử 80 STUCK, 80 zone, 64 clean_zone có hộp, 0 goal. metrics.classify cho phép joint ngay tick advance nếu đã trong vùng. Giữ điều kiện này khi diễn giải chữ “sau đó”. Bốn ô dùng lại empty, không đếm lặp.

## Thẩm quyền, giới hạn và điều kiện

DOCX đoạn 130/729 và 839/867 khác cách nêu chủ thể phát. Không tự giải quyết bằng thay đổi chuẩn. V3 §3.2, §3.5 và ACR §3 tách GLOBAL_PATH, goal cố định, receipt thật và health oracle. Safety chuẩn có jerk, dt thực, veto và FinalTwistPublisher riêng. Không chuyển cận sang ROS hoặc dùng cùng danh tính POLICY để thay payload.

Thiết kế dùng 10 × float64(obs[72]) trước action cho goal cố định, chốt ngay lần đầu, giữ khi hợp lệ, không thả vì nhiễu. Reset xóa cờ, lỗi hoặc veto ngừng và vô hiệu, giữ sự cố nhiệm vụ thật. Cần tách bộ chọn khỏi GT, mốc C37 và bộ đối chiếu. So tiền tố đủ 21 trường trước n và đầu vào, raw, clip, target B đến n. Sau đó ghi riêng candidate thực, dùng đúng target đó cho angles_for. Giữ nguyên limiter, reward, tiêu chí R2 và báo riêng guard mọi top, min chung, mọi giảm theo cặp. Chỉ có 16 key dùng chung nhiễu qua cảnh, đã dùng chọn thiết kế. Không có kiểm định độc lập hay cơ sở quy settle cho PPO.

Bảo lưu trước triển khai vì last_ticks thiếu issued từng tick. Cần Owner duyệt kênh thụ động và chứng minh không đổi R1, prefix và lịch cùng quyết định. Không chứng minh được thì dừng. Trần 80×300 = 24.000 action, 240.000 tick, tốc độ R2 quy ra 384,34 s và tăng trưởng 32,93 MiB, phân bổ tổng 2.100 s đúng. 32 MiB bổ sung chỉ khoảng 1.398 byte/action nếu chạy hết. Chưa có đo overhead hoặc bảo đảm đủ giờ, RSS, đĩa. Cần kiểm tra projection và dừng theo mốc thiết kế. resources.txt thiếu đầu kỳ.

Không chạy mã có sẵn, mô hình, estimator, môi trường, rollout, replay, build, test, runtime, bridge hoặc truy cập final_test. git --no-optional-locks status --short --branch sạch, git diff --check và git diff --cached --check không báo lỗi. Không sửa repo hay kế hoạch.

## PLAN_UPDATE_PROPOSAL

PPO-C2-38, detached HEAD e9e1cc0244e0026d36d6957ee98b175b567da573, không commit mới. R1 giới hạn, R2, C36, C37 làm đầu vào. Cận IMPLEMENTED_OFFLINE_ONLY, thiết kế DRAFT/PENDING_USER_APPROVAL, RUNTIME_NOT_APPROVED. Chuyển Owner xem xét contract chọn lệnh, chứng cứ, guard và ngân sách riêng trước mọi bước tiếp.
