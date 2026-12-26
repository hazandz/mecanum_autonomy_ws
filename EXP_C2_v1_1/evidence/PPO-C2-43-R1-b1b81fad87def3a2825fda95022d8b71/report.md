# PPO-C2-43-R1 · 25/12/2026 · INCONCLUSIVE

## Phạm vi và quyết định

OFFLINE_IMPLEMENTATION dừng ở kiểm tra trước đăng ký. Không nạp checkpoint, không suy luận. RUNTIME_NOT_APPROVED và PRODUCTION_RUNTIME_NOT_APPROVED.

Job b1b81fad87def3a2825fda95022d8b71, request PPO-C2-43-R1-20261225-REDUCED-FACTOR-01, SHA-256 b9c119102837c01e6e4632aa77b0a250add94ccf75a963b4a713d564bb06bc85. Bridge running, PID và SID 117947, cha 98480, cwd /home/hazan/codex-lanes/PPO, lane PPO, log đúng job. Đối chiếu hai lần qua /proc và SQLite chỉ đọc, băm lại mảng JSON UTF-8 gọn [lane,request_id,brief] theo bridge.py. Không tự duyệt. HEAD tách e9e1cc0244e0026d36d6957ee98b175b567da573, tree 7d57d30f04de0df205b4934d970f1679a0ece19e.

Owner đã chốt số lượng. Với mỗi tổ hợp khối và luồng, cùng B-Hybrid, một mốc dùng chung cho ba chênh lệch biến thể trừ mốc. Bốn tổ hợp cho 4 mốc và 12 biến thể, 16 lượt, 12 đối chiếu phụ thuộc, mỗi yếu tố phía hộp, yaw đầu, x hộp có 4 đối chiếu. Đây là khảo sát có mục tiêu từ C41/C42. Không mở lại số lượng.

## Điều kiện dừng trước cohort

Đọc toàn văn /home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-42-f48a7ec0b39c2c0c624cda32aa7426ea/decision.md, SHA-256 8de184fd9716d902b134cbfe26277bda5073ce41e7cd9d18896f67288d47d106, nằm trong freeze.sha256.

1. Dòng 3 nêu “hai khối hình học theo cỡ G4”, “chỉ tịnh tiến hộp theo x về xa đích” và “chưa lập tọa độ, đường, job hay quyền chạy”. C41 protocol.md, cohort.py và plan.json có 10 cặp tọa độ đầu–đích khác nhau, 10 băm luồng G4 riêng. C42 method.md chỉ ghép chẵn lẻ để mô tả. Không có quy tắc lấy hai mốc hoặc gắn hai luồng cho mỗi khối từ danh sách này. proxy.measure dùng cả tick, key và seed.
2. Kiểm tra miền và chứng nhận chỉ giới hạn lựa chọn. Từ plan.json, 10/10 mốc cũ có khe chứng nhận ít nhất 113,889517 mm khi hiển thị sáu chữ số thập phân. Ngay cả với một mốc xác định như G4_08, có tám giá trị x cũ nhỏ hơn 596 mm, từ 580 đến 594 mm cách nhau 2 mm. Tất cả đều xa đích x=950 mm hơn. Trên đường đã ghi của 08, dịch sang trái trong khoảng này giữ khe đoạn ngang 502 mm, tăng khoảng cách đoạn cuối tới hộp và vẫn cách đoạn đầu ít nhất 1430 mm theo x trước khi trừ bán kính 230 mm. Vì vậy ngưỡng 100 mm không xác định độ dịch. Đây là suy luận hình học từ số cũ, chưa chọn hay chạy cấu hình mới.
3. Dòng 5 yêu cầu chiều chênh khe trước chốt nhất quán cả bốn đối chiếu đủ dữ liệu và đổi trạng thái qua 100 mm cùng chiều trong cả hai khối. Nếu cả bốn chênh lệch cùng dấu nhưng ở mỗi khối chỉ một luồng đổi trạng thái, luồng kia giữ nguyên, không có đảo chiều hoặc thiếu dữ liệu. Văn bản không quy định rõ trường hợp này có đủ hay không. Yêu cầu R1 cấm thêm tỷ lệ hoặc tự diễn giải khi còn mơ hồ. Chưa áp dụng tiêu chí cho yếu tố nào.

## Tệp, căn cứ và kiểm tra

Đọc Architecture DOCX, AGENTS.md, PROJECT_EXECUTION_PLAN.md, CANONICAL_SOURCE_REGISTRY.md, PROJECT_PROGRESS_LEDGER.md trong phạm vi liên quan, bridge.py, C43 report và closing, C42 decision, method, findings, report, integrity.py, C41 protocol, cohort, plan và nguồn đã khóa, C39 candidate.Latch, C18-R1 round1 geometry, proxy, metrics. Chỉ đọc byte B.zip để băm. Không nhập các mô-đun này.

Hai đợt đối chiếu taskset -c 12 python3 -IB, hashlib SHA-256, kiểm tra từng thành viên. before.json và after.json có phần verified trùng nhau. C43 manifest 2/2, delivery 3/3. C42 freeze 17/17, audit 3/3, manifest 27/27, delivery 11/11. C41 before 15/15, manifest 16/16, audit 4/4, delivery 13/13. Các job và băm report khớp. C41 đủ 2366/2366 tệp, 25 manifest với 480 mục và 18 khóa với 188 mục, dùng ánh xạ diagnostic.py về prep0 của C32 theo C42. Digest e2efa3a9d6fa87b53ca1f18dc87b892c881ece39d64247b71ae73e21b751343b. C39 manifest 5211de3cc5641f9acccecc2c011a7e3b559f326002f7ca10f17c62a1c90fd5db, B.zip 4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6. git status --short --branch sạch, git diff --check, git diff --cached --check và hai dạng --quiet đều trả 0 trước và sau.

Chỉ tạo bằng chứng dừng tại /home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-43-R1-b1b81fad87def3a2825fda95022d8b71. before.json, precondition.json, after.json thuộc manifest.sha256 có SHA-256 146a5a5b119f8cf7e459785df112ed45b5d0db340ed95f5cffd0e0bb6aaa2b7e. delivery.sha256 bao gồm manifest.sha256, report.md và closing.json. Không tạo tệp đăng ký, mã chạy, trace, đánh giá hoặc audit. Không sửa kho, lane khác, dữ liệu cũ, kiến trúc, quản trị, mô hình hay thuật toán. Không stage, commit, push, build, test mô hình, pilot, huấn luyện, chạy lại, tạo job, chạy ROS, Gazebo, Nav2, HIL hoặc robot.

## Phạm vi kết luận

0 lượt, 0 đối chiếu, 0 quyết định, 0 tick, 0 vòng sửa, 0 kiểm toán độc lập vì chưa có cohort đóng băng. Không có số đo mới về khe trước chốt hoặc toàn lượt, thời điểm qua ngưỡng, hướng lệnh, phanh, goal, giữ, zone, clean-zone, quay lại, va chạm, OOB, STUCK, thời gian, quãng đường hay sai số. Cả ba yếu tố chưa đánh giá. Không dùng NO_CLEAR_FACTOR_DISCRIMINATION khi thiếu dữ liệu.

Giữ kết luận lịch sử C43 INCONCLUSIVE, C42 PARTIAL_FINDINGS / PRE_TRIGGER_VIOLATION_CONFIRMED trên 5/5 G4 top, C41 LIMITATIONS_FOUND_IN_THIS_STRESS_SAMPLE. Theo C42, bắt đầu vi phạm trước chốt 1,12–1,46 s, cực tiểu trước chốt 0,38–0,52 s. Đường hình học trên 100 mm không chứng minh bám động học, an toàn hay nguyên nhân duy nhất. Giữ C40 tổng thể INCONCLUSIVE, R2 metrics PASS với giới hạn truy nguyên và độc lập tiến trình, R1 chấp nhận một phần, khác biệt phân loại LiDAR 8 m, yaw rất nhỏ, T11 NOT_RUN, vấn đề hình học C35 và C35-R1 INCONCLUSIVE, giới hạn phần đuôi C37, kiểm toán cùng phiên C39 và khoảng trống theo dõi.

## Tài nguyên

Mốc đầu df -Pm 3441 MiB và df -Pi 5644250 inode trống. Hai đợt băm dùng một luồng tính CPU 12. Đến mẫu trước ghi báo cáo 232.41 s kể từ BOOTTIME 211622,86. Thấp nhất trong mẫu đến đây 3439.82 MiB và 5644246 inode trống. RSS đỉnh riêng worker 901040 KiB, tiến trình kiểm tra 21476 KiB. Bộ đếm worker write_bytes 6090752, wchar 7098496, log bridge 133982 byte. closing.json ghi thêm mẫu gần chốt và dự phòng ghi. Không xóa hoặc thu hồi. Theo dõi rời rạc, có khoảng trống từ lúc khởi động và giữa các đợt. Không chứng nhận đỉnh đồng thời toàn cây, mọi ghi hạ tầng hoặc phần sau mẫu cuối.

## PLAN_UPDATE_PROPOSAL

PPO-C2-43-R1, HEAD tách, base và commit hiện tại e9e1cc0244e0026d36d6957ee98b175b567da573, không nhánh hay commit mới. Bằng chứng kiểm tra ngoại tuyến, INCONCLUSIVE. Đã đối chiếu đầu vào và xác nhận phân bổ 4/4/4. Cần Owner xác định hai mốc, luồng ghép, phép dịch x và cách xét trạng thái theo luồng trước bất kỳ suy luận nào. Ưu tiên nghiên cứu khe toàn đường 10 cm. Sai số đích 5 cm chỉ để mô tả trong tương lai. Không tự mở lượt tiếp, không sửa plan hoặc ledger.
