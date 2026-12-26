# B2.3 · Bản nguồn để kiểm toán tĩnh

**Bàn giao một phần. B2.3 mở, 0/29. RUNTIME_NOT_APPROVED.** Không chạy mã trong cây này. Các trường phê duyệt trong cấu hình và các quyền được mô tả trong mã chỉ phản ánh ngữ cảnh lịch sử. Bản này không cấp quyền, thay đổi kiến trúc hoặc xác nhận kết quả trên robot.

## Phạm vi tại ngày 26/12/2026

Có 334 tệp nguồn, cấu hình, công cụ và kiểm thử cùng sáu tài liệu. Trong 6.074 mục kiểm kê ban đầu, 5.687 mục trùng Git, lịch sử, nền, tiền nhiệm hoặc ngoài B23 được giữ ngoài tập chính. Sổ SOURCE_MANIFEST.tsv có một dòng cho từng mục trong 387 mục chính, kể cả các phiên bản có byte giống nhau.

| Nguồn | Nguyên byte | Bản chuẩn hóa | Chỉ dẫn chiếu | Loại |
|---|---:|---:|---:|---:|
| Git B23 | 259 | 7 | 16 | 3 |
| AUTO-01 | 10 | 2 | 0 | 1 |
| AUTO-02 | 15 | 1 | 0 | 7 |
| AUTO-03 | 31 | 0 | 0 | 22 |
| AUTO-04 | 9 | 0 | 0 | 4 |
| Tổng | 324 | 10 | 16 | 37 |

## Cách đọc các phiên bản

- `source/` giữ cấu trúc của Git tại 94f1f3beb21d9376ae45814bfb416ca902fc8f80 trên nhánh roadmap-b-b23-local-training-integration. Mốc riêng này khác với lịch sử công khai. Plan rev.0.10.17 và Ledger ghi B2.2 CLOSED / INTEGRATED, B2.3 chưa bắt đầu ở thời điểm ghi. Các thay đổi cục bộ sau đó không tự cập nhật Ledger.
- `automation/` giữ đường dẫn tương đối của các gốc ngoài Git. AUTO-01 nằm trực tiếp dưới gốc này. AUTO-02 gồm bản đầu và corrective-r1. AUTO-03 tách theo ứng viên và lần đối chứng. AUTO-04 là R1 v2. Không phủ ứng viên lên nguồn Git.
- Đối chiếu `local_training_ingress.py` ở Git và thư mục AUTO-03 có tên chứa `w1-performance-corrective`. W1 có thêm bốn bản kiểm thử trong cây ros2_ws. Kiểm thử native T05-C và W1 được giữ riêng. Hai bản **b23_runner.py đều vắng**. Không thể kiểm trực tiếp toàn bộ bộ thực thi, việc cấp quyền vào callback, thứ tự dừng và vòng đời điều phối. Các kiểm thử chỉ cho biết điều kiện cần kiểm.

## Ngoại lệ và tác động

| Mã trong sổ | Lý do | Giới hạn kiểm toán |
|---|---|---|
| CHECK | Định danh trong phép kiểm quyền và ràng buộc phục hồi | Thiếu runner Git và W1, không thể xác lập thứ tự toàn tuyến |
| ASSERT | Đường dẫn cá nhân nằm trong assertion | Thiếu một phần fixture, kiểm tra cô lập và probe |
| ID | Gắn định danh, môi trường hay quyền của lượt cụ thể | Không tái lập chuỗi điều phối hoặc xác minh AUTO-04 trọn vẹn |
| PROMPT | Chỉ dẫn thô hoặc mã sinh chỉ dẫn | Thiếu giao tiếp tổng hợp AUTO-02 |
| META | Truy vấn metadata công việc hoặc tham chiếu nhật ký riêng | Không tái hiện kiểm toán nguồn gốc và cách khởi chạy liên quan |
| HISTORY | Chứa dữ liệu lịch sử riêng hoặc thông tin môi trường gốc | Không tái hiện phép thử phục hồi, tài nguyên hay lệnh biên dịch gốc |
| WS | Khoảng trắng cuối dòng hoặc dòng trắng cuối tệp, không được tự sửa | Thiếu một phần công cụ rebind và T05-C |
| RIGHTS | Quyền phân phối mô tả robot chưa rõ | Chỉ dẫn chiếu 11 tệp đã công khai khớp byte, không cấp phép lại |
| WS-REF | Năm tệp có dòng trắng cuối tệp | Dùng liên kết Git cố định để đọc kiểu lõi và cấu hình đóng gói |

Sổ chỉ ghi nhóm cho mục bị loại. Không có bản công khai khớp đã xác minh để dẫn chiếu cho các bộ sinh chỉ dẫn và công cụ metadata bị loại. Không kèm oracle riêng, guard, packet, log, hồ sơ nội bộ, bản cài, dữ liệu huấn luyện hoặc bằng chứng thô.

## Kết quả lịch sử được thuật lại

- Ma trận campaign có 29 mục NOT_RUN. Hồ sơ cũ ghi 383 kiểm thử M1, trong đó có 270 lịch. D1 và bốn lỗi T05-C lịch sử vẫn được bảo lưu. Bản sửa oracle T05-C được báo cáo đạt 19/19 assertion, 248 lượt trên 234 mã kiểm thử. Không cộng dồn các tập giao nhau.
- R01a chẩn đoán dừng ở reset đầu, W1 STALE, worker thoát 1, INCOMPLETE. Từ A97 tới RESET_W1 là 173,048176 ms so với hạn 100 ms. Kết quả này không đo ứng viên W1 mới. Hồ sơ W1 nêu 1.359 mã kết hợp, ba mục bỏ chọn ban đầu và thiếu xác nhận kết thúc từ hệ điều hành dù pytest báo 0.
- AUTO-01 có 29 mô phỏng giả lập, AUTO-02 có thử nghiệm tổng hợp. Hồ sơ AUTO-04 v2 nêu 12/12, 38/38, 51/51 và 40/40 trong phạm vi ngoại tuyến với giới hạn độc lập. Không xác nhận lại các số này. Không có kết quả mới về runtime, huấn luyện, HIL hay Gate.
