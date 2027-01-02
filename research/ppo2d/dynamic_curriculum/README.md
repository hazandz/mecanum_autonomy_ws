# PPO-NEXTGEN-03 · Curriculum động trên Python2D

Ứng viên nghiên cứu DEV_ONLY, không cấp quyền chạy hoặc thay thế tailFK. POWERED_MOTION_BLOCKED.

Mã bổ sung dùng thư mục evidence mới, nguồn R2 đã ghim, Python cô lập và các phụ thuộc cục bộ đúng băm. Không phát lại các lượt đã tiêu. Không đưa trọng số, vết hoặc dữ liệu đo lên Git.

- precheck.py kiểm CP1792, dữ liệu và dấu tiêu R1/R2. Phụ thuộc engine.py, audit2.py và verify_next.py của bộ R2.
- dynamic.py tạo hai lịch khớp seed, khóa tập, khôi phục critic, huấn luyện từng khối và chọn MIX bằng DEV. Trước khi gọi seal cần đủ các tệp SOURCE_MAP.json, kể cả train.json. Lịch học thực lấy từ out/<nhánh>/train.lock.
- finish_seal.py lưu cách tiếp tục riêng của job sau khi bổ sung train.json trước lượt đầu. Đối chiếu khóa trước khi ghi. Không dùng để khởi chạy lần khác.
- exposure.py kiểm cùng thứ tự minibatch và đếm pha từ rollout. review.py kiểm checkpoint, GAE, T5, Q23, cảm biến 81D và sự kiện. summary3.py tách cổng tĩnh và chênh từng cặp. Phép so sánh chính kế thừa tables2.py.
- provenance3.py và provenance3.json ghi nguồn, cấu hình, checkpoint và quyết định chọn. METHODS.md mô tả quy trình và giới hạn.

Chỉ áp dụng §§23.2–23.3 cho nghiên cứu Python2D. Không đổi authority, không dùng lịch sử làm đầu vào và không mở runtime.
