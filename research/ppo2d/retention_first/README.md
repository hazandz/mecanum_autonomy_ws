# PPO-NEXTGEN-02 · RETENTION-FIRST

Đề xuất nghiên cứu Python2D DEV_ONLY, không tích hợp và không cấp quyền chạy. Giữ tailFK, POWERED_MOTION_BLOCKED.

Đây là phần mã bổ sung trên đúng artifact R1 được ghim trong provenance2.json. Cần nguồn kế thừa, gói actor, CP cha, phiên bản Python và chuỗi đo gyro cục bộ đã kiểm băm. Không đưa trọng số, rollout hoặc dữ liệu đo lên Git. Mã dùng thư mục artifact của job làm thư mục hiện hành. Không chạy lại seed, rollout hoặc panel đã tiêu.

- audit2.py đối chiếu mốc R1, kiểm mức không cập nhật, GAE và thống kê train.
- retention.py khóa tiêu chí, tách seed, điều phối sàng lọc và chấm cặp, dùng gyro ở đường đo khi đánh giá.
- continue2.py tiếp tục LOW từ CP512 theo tín hiệu thời gian. Job dùng tệp này cho lần tiếp tục duy nhất.
- tables2.py tính thống kê từng cặp và danh sách lỗi.
- verify2.py đối chiếu checkpoint, Q23 và 81D từ vết đã ghi.
- provenance2.json ghi cấu hình, băm phụ thuộc, quyết định chọn và mốc thực. MICRO chỉ dự trù.

Giữ hiệu lực §§23.2–23.3. Không dùng §23.4, không thay hợp đồng actor hoặc cấu hình hệ thống.
