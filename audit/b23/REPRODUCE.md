# Đối chiếu bản công bố

**STATIC AUDIT ONLY · Không chạy, không dùng làm nguồn có thẩm quyền.** Đây là commit gốc không cha. Không có lịch sử, thành phần cài đặt hay quyền runtime đi kèm.

1. Cố định commit đang đọc. Dùng `git rev-list --parents -n 1 HEAD` và `git rev-parse HEAD^{tree}` trong bản sao cô lập để đối chiếu biên nhận phát hành. Dòng đầu chỉ có một SHA. Kiểm tra danh sách bằng `git ls-tree -r HEAD`. Tất cả blob ở chế độ 100644. Không nhập module hoặc chạy hook.
2. Từ gốc có byte nguyên bản của commit, dùng `sha256sum -c audit/b23/SHA256SUMS`. Tệp tổng kiểm liệt kê mọi blob khác, có chú thích kích thước tài liệu. Không tự băm chính nó. Git tree ràng buộc cả tệp tổng kiểm. Không đổi kết thúc dòng.
3. Đọc TSV theo UTF-8, phân tách bằng tab. Số thứ tự bám theo tập chính, không phải mã lượt. Mỗi dòng exact hoặc normalized-copy có đường dẫn trong cây, byte và SHA-256 của **bản công bố**. Với reference-only, liên kết trỏ đến blob đã đối chiếu ở commit công khai cố định. Các dòng excluded chỉ cho biết nhóm và mã ngoại lệ. Dấu gạch biểu thị trường không áp dụng. Xem STATUS.md để giải thích.
4. Bản normalized-copy chỉ thay tiền tố thư mục cá nhân bằng `/STATIC_AUDIT_HOME` hoặc địa chỉ liên hệ của maintainer bằng `maintainer@example.invalid`. Giữ nguyên tên ghi công, giấy phép và giá trị pin. Các pin có thể không khớp bản sao, kể cả khi tệp chứa pin là exact. Không đổi pin để chạy. Không công bố bảng đảo ngược.
5. Đối chiếu riêng từng gốc. Không dùng bản trước thay cho tệp vắng. Không thể dựng lại đầy đủ hệ thống, kiểm chứng chuỗi ACK toàn tuyến hoặc xác lập tính tương thích chỉ từ bản bàn giao này. Bản chuẩn hóa chưa được thực thi.
