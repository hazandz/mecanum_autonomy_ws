# Quyết định và đường găng đề xuất

Chỉ là đề xuất. Không tự mở job, sửa mã, duyệt công bố hoặc runtime.

## P0 · Bàn giao và độ tin cậy

1. **Quyết định bàn giao đã ghi nhận.** Owner duyệt phương án A của R1. Giữ ứng viên gốc riêng do C/src/packet.py 17–33 ràng buộc cả đường dẫn và byte. Bản sao chỉ dùng cho audit tĩnh. Quyết định này không đóng P0 kỹ thuật.
2. **Đối chiếu theo tệp.** 125 hàng BYTE_IDENTICAL và 11 hàng NORMALIZED thay cho hai nhóm giữ để xét của snapshot gốc. Bảo toàn nguồn kế thừa, config, fixture, đoạn dùng sinh synthetic và biến thể trùng hash trong tập chọn. EXCLUDED vẫn nằm ngoài Git.
3. **Phạm vi thay thế.** C/src/assets.py 6, src/session_main.py 1, src/storage.py 6, checkpoint/history.py 3, checkpoint/preflight.py 3, checkpoint/scope 2, link.json và manifest.json dòng 1. B/derived/manifest.json 1, r1/baseline/src/wire.hpp 87 và r1/t01.py 14. preflight.py còn chỉ vào kho trạng thái nội bộ. Đây là vị trí đầu tiên ở mỗi tệp. Xem đầy đủ 77 vị trí tại SOURCE_MANIFEST.tsv.
4. **P0-2 và P0-6 có thể phân tích song song.** Cần căn cứ về phạm vi PID/procfs và mọi chủ chung net/IPC, kiểm đúng nguồn dư, giả chủ, thay chủ và tập mất kể cả flush. Phân lập kiểm gửi/nhận và sửa Stub ở phạm vi được duyệt riêng. Với thư viện, đối chiếu tập thực thi từng vai trò khi còn giữ callback, kể cả vùng ẩn danh, không miễn trừ libffi tùy ý.
5. **P0-5** cần tiêu chí đồng nhất kiểu RAM và JSON, xác nhận deadline caller, danh tính, terminal, exit, reap và residue. Hồi quy âm phải không tạo ACK dương. Điều kiện xem xét tiếp là A/B 24/24, terminal 6/6, lô kết hợp đi hết, đọc lại abfinal không lỗi, bảo toàn mẫu số đã khóa và có review riêng cho ba P0. Các số đếm tự chúng chưa đủ.

## P1 · Hợp đồng chung

B2.3 xác nhận revision thực dùng cho noisy odom, KIN, bridge, QoS, hệ thời gian và backend. PPO xác nhận scale, checkpoint, model, frame, provenance và phép chọn previous Final tại cutoff. S2R cung cấp đối chiếu từng tia, mapping, đồng hồ và độ bất định. Đề xuất một bảng ca chuẩn chung cho lidar.py, Step07, Safety và bộ phân loại, bao gồm no-return, zero, vùng mù và đảo chiều. So nghĩa dữ liệu trước khi đề nghị hợp nhất module. Giữ riêng ACK phiên, receipt phát, application và ACK vật lý. Không dùng reference chia 5 và chia 10 thay nhau.

## P2 · Điều kiện xác nhận

Đường găng kỹ thuật ngắn nhất dự kiến là quyết định phạm vi isolation và binding → ba P0 song song với đối chiếu giao diện → hồi quy ngoại tuyến và review hash chung → Owner xem xét quyền đo riêng. Chỉ sau đó mới có cơ sở bàn về phiên Gazebo chẩn đoán. HIL và xe thật phụ thuộc phép đo M01–M12, Gate 3/4, phần cứng và phê duyệt riêng. Không có ETA runtime.

Ước lượng lập kế hoạch nếu đủ pin, đủ người và có ủy quyền mới, 0,5–1 ngày công cho phân loại quyền, 1–2 ngày công cho đối chiếu giao diện, 3–6 ngày công cho ba P0 và 1–2 ngày công cho hồi quy, review. Chưa bao gồm điều chỉnh kiến trúc, thời gian Owner, chờ thiết bị hoặc đo thật.
