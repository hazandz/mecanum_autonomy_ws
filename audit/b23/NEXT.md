# Vấn đề cần Workspace xem xét

B2.3 giữ 0/29 và RUNTIME_NOT_APPROVED. Các bước dưới đây là đề xuất kiểm toán, chưa cấp quyền thực hiện.

## P0 · Hai ranh giới còn mở

- P0-1 cần đối chiếu thời điểm mất quyền, phát hiện lỗi, phát thật và setter NEW/HELD. Đóng ở Final không tự thu hồi hàng đợi native. Kiểm từng trục khi lỗi xen giữa hai setter và chứng minh đường zero độc lập. Đối chiếu PreUpdate trong backend_system.cpp với các kiểm thử native.
- P0-2 và F03 còn OPEN/FAIL. Hồ sơ cũ nêu STOP sau chọn Task nhưng trước khi vào handler. Phân biệt quyền vào wait (G), quyền vào handler (H) và thời điểm take. Wait 10 ms có thể vượt ngân sách 2 ms trước callback đầu. Xem test_f03_witness trong test_w1.py và test_b23_backend_executor_r1.py. Cần nguồn runner được phép xem để xác định trật tự thật, giữ dữ liệu đã take và kiểm thu hồi. ACK muộn không chứng minh thời điểm STOP.
- Bảy pin thư viện khác mốc cũ vẫn cần giải trình. Cần bằng chứng W1 trên đúng phiên bản. Chưa có định nghĩa P0-3 có thẩm quyền trong phạm vi rà soát.

## P1 · Bằng chứng cần bổ sung

Đối chiếu B1, receipt v2, ràng buộc cutoff, F01 và đối chứng oracle T05-C. Cần xác minh kết thúc tiến trình, các ca âm, binding cấu hình, world và asset trên cùng phiên bản trước khi xem xét R01a. Thứ tự trong campaign là offline, smoke, fault_task rồi soak. R07b và R09b có điều kiện phê duyệt riêng. R08 đòi cùng lượt 30 reset, 1.000 issuance, 1.000 bước áp và 1.000 commit. Không cộng chẩn đoán cũ.

## P2 · Câu hỏi liên lane

- PPO C2-48 có dùng đúng thứ tự 81/3, scale, vy, lệnh cuối, bootstrap tại cutoff và cách loại lỗi hạ tầng không? Thành phần nào sở hữu decoder và quyền reset?
- S2R DP-23-R2 sẽ ghép frame, đồng hồ, QoS, identity và ACK như thế nào? Đâu là bằng chứng đo giới hạn, watchdog và dừng độc lập trên phần cứng?
- Cần đối chiếu quyền sở hữu adapter, limiter và bộ đếm để tránh hai nguồn cùng điều khiển. Chưa đọc lane khác hoặc kết luận tương thích. Không tự mở lượt tiếp theo.
