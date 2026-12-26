# PPO-C2-43 · 25/12/2026 · INCONCLUSIVE

## Phạm vi và căn cứ dừng

OFFLINE_IMPLEMENTATION chỉ đến bước kiểm tra điều kiện đầu vào và lưu bằng chứng dừng. Chưa đăng ký thiết kế hay nạp mô hình. PRODUCTION_RUNTIME_NOT_APPROVED.

Job 004cf5588af53038655db3234bf3a043, yêu cầu PPO-C2-43-20261225-FACTOR-ISOLATION-01, SHA-256 c546c11b040734f911a52b79d29c917259c80510e5138ff6b93f7877998a05d7. Bridge báo running, PID 117126, SID 117126, cha 98480, khớp cwd, log, phiên hoạt động và digest tính lại theo bridge.py từ lane, request_id, brief. Không tự phê duyệt. Worktree /home/hazan/codex-lanes/PPO, HEAD tách e9e1cc0244e0026d36d6957ee98b175b567da573, tree 7d57d30f04de0df205b4934d970f1679a0ece19e.

C42 tại /home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-42-f48a7ec0b39c2c0c624cda32aa7426ea/decision.md, SHA-256 8de184fd9716d902b134cbfe26277bda5073ce41e7cd9d18896f67288d47d106, thuộc freeze.sha256. Dòng 3 ấn định hai khối hình học, mỗi khối có mốc và ba biến thể riêng (phía hộp, đảo yaw đầu, dịch x xa đích), mỗi cấu hình có hai luồng nhiễu ghép. Dòng 5 yêu cầu chiều chênh khe trước chốt nhất quán trên cả bốn đối chiếu đủ dữ liệu và đổi trạng thái qua 100 mm cùng chiều ở cả hai khối. Đảo chiều theo luồng hoặc thiếu dữ liệu thì chưa phân biệt được. Khi không chốt phải báo riêng. Giữ độc lập các cổng C41.

Dòng 7 dự trù 16 cặp B/H vì 2 × 4 × 2 = 16 điều kiện, mỗi điều kiện có hai thuật toán. C43 chỉ cho phép B-Hybrid ở hai nhánh và yêu cầu đúng 16 cặp khác nhau một yếu tố. Trong từng tổ hợp khối và luồng, chỉ có ba đối chiếu mốc với biến thể. Ghép hai biến thể sẽ đổi hai yếu tố. Do đó có 2 × 2 × 3 = 12 đối chiếu, phân bổ 4/4/4. Dùng chung mốc chỉ cần 16 lượt B-Hybrid riêng biệt. Đếm hai lượt cho mỗi đối chiếu cũng chỉ ra 24 lượt và lặp mốc. Không thực hiện phương án nào.

Điều kiện dùng 6/5/5 khi thiếu phân bổ không giải quyết được quy tắc bốn đối chiếu đã định. Thêm bốn cặp cần quy định ngữ cảnh và cách tính chúng vào tiêu chí, hoặc phải lặp lại điều kiện. Không tự chọn bốn trong năm hay sáu, đổi mẫu số, bổ sung luồng hoặc lặp mốc. Theo điều kiện dừng của C43, chưa có thiết kế phù hợp để chạy. Không kết luận về ảnh hưởng của yếu tố nào.

## Kiểm tra và tệp

Đọc Architecture DOCX, AGENTS.md, kế hoạch, registry và ledger trong docs/governance theo phạm vi, C42 decision, method, findings, tables, signals, cases, windows, audit_result, report và cách đối chiếu tại integrity.py. Đọc C41 protocol.md và plan.json, C39 candidate.py phần Latch, các định nghĩa liên quan trong C18-R1 round1. Chỉ băm B.zip, không giải nén hoặc suy luận. Không nhập mã đánh giá.

Hai lần đối chiếu bằng Python 3 -IB với taskset -c 12, hashlib SHA-256, SQLite chỉ đọc, /proc và Git. Kiểm tra từng thành viên và số lượng, đối chiếu trực tiếp danh sách files, manifests và locks C41, dùng ánh xạ diagnostic.py sang prep0/diagnostic.py của test.lock C32 theo C42. Kết quả trước và sau trùng nhau tại before.json và after.json. C42 freeze 17/17, audit 3/3, manifest 27/27, delivery 11/11. C41 before 15/15, manifest 16/16, audit 4/4, delivery 13/13. Hai report.md khớp. C41 có 2366/2366 tệp, 25 manifest với 480 mục, 18 khóa với 188 mục. Digest danh sách e2efa3a9d6fa87b53ca1f18dc87b892c881ece39d64247b71ae73e21b751343b. Bao gồm manifest C39 5211de3cc5641f9acccecc2c011a7e3b559f326002f7ca10f17c62a1c90fd5db và checkpoint 4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6. Git status --short --branch sạch, git diff --check, git diff --cached --check và hai dạng --quiet đều trả 0 trong lane PPO. Không sửa hoặc stage tệp kho, không commit, push hay đổi lane.

Chỉ tạo bằng chứng tại /home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-43-004cf5588af53038655db3234bf3a043, gồm hai JSON, manifest.sha256 (5bf3dfd306d96b6402d738150581e52a70ed487e767471c50d6e9eb731a8cd72), report.md, closing.json và delivery.sha256. Không có audit.sha256 vì chưa có cohort đóng băng. Không có harness, cấu hình, pilot, huấn luyện, sửa thuật toán, retry, build, test mô hình, ROS, Gazebo, Nav2, HIL hay robot. Số cặp, lượt, quyết định, tick, vòng sửa và kiểm toán mới đều bằng 0. Các chỉ số theo cặp, khe, ngưỡng, hướng lệnh, thời điểm, phanh, đích và giữ, zone, clean-zone, quay lại, va chạm, OOB, STUCK, sai số và quãng đường đều chưa đo. Không dùng số lịch sử để điền.

## Giới hạn bằng chứng

Theo dữ liệu và báo cáo C42, 5/5 G4 top vi phạm trước chốt 1,12–1,46 s, cực tiểu trước chốt 0,38–0,52 s. B và H trùng quỹ đạo trước chốt. Chứng nhận hình học khoảng 113,889517 mm chỉ hỗ trợ khe hình học trên 100 mm. Chưa chứng minh khả năng điều khiển hay nguyên nhân duy nhất. Giữ C41 LIMITATIONS_FOUND_IN_THIS_STRESS_SAMPLE, C42 PARTIAL_FINDINGS và PRE_TRIGGER_VIOLATION_CONFIRMED. Theo hồ sơ cũ, C40 và C40-R2 tổng thể INCONCLUSIVE, phần số R2 PASS, nguồn gốc UNVERIFIABLE và độc lập chỉ ở mức tiến trình. R1 được chấp nhận một phần, còn hai sai khác phân loại LiDAR thô tại 8 m, yaw rất nhỏ, T11 NOT_RUN. C35 và C35-R1 INCONCLUSIVE, C37 chỉ có đuôi chín trường so với băm đầy đủ ở R2, C39 kiểm toán cùng phiên, còn khoảng trống giám sát. Không nâng cấp kết luận cũ.

## Tài nguyên

Mốc đầu df -Pm 3454 MiB trống, df -Pi 5644276 inode trống. Tới mẫu trước báo cáo 172.43 s từ khi PID bắt đầu, thấp nhất trong các mẫu kiểm tra 3444.85 MiB và 5644270 inode trống. Một luồng tính kiểm tra. RSS worker cao nhất đã lấy mẫu trong hai đợt 462012 KiB, đỉnh riêng tiến trình kiểm tra 21332 KiB. Bộ đếm /proc của worker tới mẫu này write_bytes 5320704, wchar 6373178, log bridge 108283 byte. Có thể trùng giữa các bộ đếm. closing.json ghi thêm mẫu khi chốt. Không thu hồi dữ liệu. Lấy mẫu rời rạc, chưa bao phủ liên tục từ đầu, không xác nhận cực đại tuyệt đối toàn cây hoặc tổng ghi hạ tầng ngoài tiến trình và sau khi chốt.

## PLAN_UPDATE_PROPOSAL

PPO-C2-43, HEAD tách tại e9e1cc0244e0026d36d6957ee98b175b567da573, không có nhánh hoặc commit mới. Chỉ có bằng chứng kiểm tra ngoại tuyến, INCONCLUSIVE, RUNTIME_NOT_APPROVED. Đã đối chiếu định danh và các đầu vào đã khóa. Còn vướng số cặp và tiêu chí xét tín hiệu. Owner cần quyết định số đối chiếu và mẫu số cho từng yếu tố trước khi cho phép bất kỳ thực nghiệm nào. Không sửa plan hay ledger, không tạo job kế tiếp.
