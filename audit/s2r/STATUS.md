# S2R · Bản sao để audit tĩnh · 26/12/2026

**DP-23-R2 vẫn BLOCKED và chưa được Owner nghiệm thu.** Owner nghiệm thu kiểm kê và hồ sơ nội bộ của snapshot gốc. Việc bàn giao chỉ phục vụ đối chiếu với B2.3 và PPO. Không thay quyết định kỹ thuật, tiêu chí, contract hoặc quyền runtime.

Job S2R-PROJECT-AUDIT-SNAPSHOT-01-R1 `70ca4e7fb1e8f3b0c3d91edaeb728d6c`, SHA-256 `52db900c497affabca43fa427b3954057d190490d1f74739a3c948d292acc279` theo JSON gọn UTF-8 [lane, request_id, brief]. Phương án A cho phép thay literal đường dẫn riêng trong bản sao của 11 tệp. Job gốc không tạo commit, không push, công bố 0 tệp. Pin REPORT.md gốc `981dea7dc3d639a648777aa014bee092d75ae4f86d147c724f219aa4a5bdef85`, SOURCE_MANIFEST.tsv gốc `27d55132f39e5d262c28453047a5f7aba417dc1beb91bb939fe261395cbf150b`. Các nhận định lịch sử bên dưới lấy từ bộ hồ sơ đó. R1 chỉ so lại pin, nguồn, metadata và điều kiện công bố, không chạy lại kiểm thử hay audit độc lập.

## Phạm vi và nguồn

- Job Ubuntu Codex de14e85954655cae14ad1ff7a5ab405c, SHA-256 a46463c52cb9105473abaaa82bb2ba4eca588369df818c7d0719789057af24d8 khớp JSON gọn UTF-8 [lane, request_id, brief]. Riêng brief có SHA-256 4b19bfdec5745afee22e425fb9d5e5a728d0f415b004197b3aef0e2dc8e4d7c2.
- W là worktree sim-to-real/implementation, HEAD 72d70fbe028f07beb6f500abf0c41e4b0e34aea5, tree c2ce467eb6bc6411cfc2cc592867014c78bde21d. A là vùng artifact S2R. B, R và C lần lượt là A/DP-23/candidate, A/DP-23-R1/candidate và A/DP-23-R2/candidate. Tên tệp ngắn trong mục R2 tính từ C.
- Ưu tiên Architecture DOCX 432eeac363a595cfcf7e81c4b66054fb674dba140a2ef3cffecd617ab8136204 rồi quyết định đã duyệt. Đã đọc AGENTS, Plan, Registry, Ledger, ACR Roadmap B, hồ sơ docs/sim_to_real. Ledger cuối về U6 giới hạn telemetry, không xác lập HIL. Không dùng kết quả script để đổi contract.

## Mốc theo nguồn

| Mốc | Căn cứ và giới hạn |
|---|---|
| AUTO-00/01/02 | S2R_PROGRESS.md phần Các gói và S2R_DECISIONS.md 27–53 ghi nhận PARTIAL, PASS_OFFLINE, PARTIALLY_INTEGRATED_OFFLINE. Riêng INT-KIN-01 được Workspace tiếp nhận offline ở da3eea71477c463add20227cfaad63fe122b737c. Candidate AUTO-02 R2 a3bfa8fb7a5e88950be6b866a460fafd6bb1a337 khác DP-23-R2. Hai object này vắng tại W. Không thay bằng bản ở HEAD. |
| DP-03…10 | Không thấy root riêng 03/04/05/07/09, phù hợp báo cáo STORAGE-01. DP-11 ghi DP-09 NO-GO. Có 06-R1, 08/R1/R2, 10/R1. DP-10-R1 v3 cung cấp baseline. Không gán nghiệm thu từ tên thư mục. |
| DP-11…16 | Theo DP-12 dòng 47, Owner đã nghiệm thu DP-11. Job gốc đọc được báo cáo DP-11 qua bridge. DP-12 là đặc tả, DP-13/R1 là nguồn thử, DP-14 ghim môi trường T01, DP-15/R1/R2 là các biến thể trước DP-16 NO_GO. |
| DP-17…21-R1 | Theo refs 18/19/20/21/21-R1 trong B/checkpoint, sau 17/R1, DP-18 NO_GO, 19 chỉ xử lý tương thích partition, 20 và 21/R1 BLOCKED. Không sử dụng packet cũ. |
| DP-22 | B/checkpoint/refs/22 mở đầu BLOCKED, §10 về điều kiện xử lý và quyền. SHA-256 ff73ecf59b56c50c1acfcde41113434b8b3eac8144772c6b621be5a6aa6bfd1d. A01 giữ mọi khoảng dương dưới 200 ms kể cả flush, A02 kiểm đúng tập mất theo chủ. |
| DP-23 | A/DP-23/AUDIT.md 1–3 ghi timeout thiếu readback và kiểm tái sử dụng, hai ca A/B sai lỗi đầu, thiếu isolation, binding và terminal. BLOCKED. |
| DP-23-R1 | Job 828f54b879ee6d4f4f27c32996b53ac5 theo báo cáo R2. Whole 21/21, A/B 24/24, IPC 28/28, SYNTHETIC 9/9 theo hồ sơ. BLOCKED, Owner nghiệm thu có giới hạn theo chỉ thị. |
| Lưu trữ | STORAGE-01 chưa xác nhận dung lượng thu hồi. STORAGE-02 là thử nghiệm lưu trữ, 44/44 checksum. Không có root hoặc ID xác minh được cho STORAGE-03 trong nguồn được phép. Không suy ra quyền dọn. |

Không tìm thấy mốc kỹ thuật mới hơn R2 trong các root và metadata S2R hiển thị. Bridge chỉ hiển thị một phần lịch sử. Những mốc chưa có pin không được coi là vắng trên toàn hệ thống.

## DP-23-R2

Job 01bbb13a2f9d204cd52167b27288126c, digest 12b5f7058fa0eb1d94ea228b2ff889f3a05b341fb9e834b93d08340b1f8d2a06. Bridge trả done, báo cáo và audit ghi BLOCKED. Owner chưa nghiệm thu. SHA-256 văn bản báo cáo bridge 41aa3b2730eb63d9de8a8a0321c6ecdf03e1b2d0a55e298ae0a10261c96b22fe.

Theo biên nhận gốc, đã đối chiếu đủ sáu pin trong SOURCE_MANIFEST.tsv, 12/12 checksum gốc, 2.007/2.007 thành viên, 2.290/2.290 mục freeze.tree kể cả metadata, 65/65 pin mỗi vòng, 215 tham chiếu và 73 gzip. Job gốc đã đọc theo luồng, so SHA-256 nén và giải nén, kích thước. Chỉ kiểm tính toàn vẹn. 11/11 checksum gốc R1, 50 thành viên chọn lọc R1 và 341 thành viên chọn lọc B khớp manifest.

Các số sau lấy từ REPORT.md 44–79 và AUDIT.md 19–65 của R2. Hai vòng sửa và một audit đã dùng hết trong job cũ. DP-19 26/26, IPC 28/28, whole 21/21, A/B 22/24, terminal 5/6, SYNTHETIC 9/9. Chín bộ cùng nguồn, không phải chín lần đo độc lập.

- **P0-2**. Registry kiểm SCM_CREDENTIALS, parent, birth và namespace. census ở src/isolation.py 12–33 chỉ liệt kê phạm vi procfs đang thấy. Tiến trình ngoài PID namespace có thể chia sẻ net/IPC. Chưa có bằng chứng bao phủ. checkpoint/independent.py 61–63 dùng chung Registry gửi/nhận, bộ đếm đã lên 1 khi gói đầu mang 0 nên dừng observer/identity. Chẩn đoán fork riêng bác nguồn dư/giả chủ, không thay lô lỗi.
- **A/B**. log/ab.py 108–134 tạo Stub thiếu role, src/boundary.py 81–85 dùng self.role trong Live.close. B_normal và B_late bị AttributeError, che cả lỗi đầu kỳ vọng ipc/first ở B_late. B_relay và B_relay_reverse qua. Đây là lỗi ở biên thử. Readback trả 1 khi kiểm abfinal, xem checkpoint/readback.py 134 trở đi.
- **P0-5**. checkpoint/extra.py 23–39 so terminal trong RAM với JSON. Khóa PID nguyên và tuple đổi thành khóa chuỗi và mảng. term_late vẫn FAIL dù hai JSON lưu bền khớp, có SIGKILL, exit −9, reap, residue rỗng và bác dùng lại. CLEANUP_UNKNOWN, thiếu final.json và ACK dương. Xem checkpoint/remaining.py 7–25. Không chứng minh độ bền trước mất điện.
- **P0-6**. link.json có 300 tệp, 21 gốc ELF, 9 gốc động. 15/15 mapping interpreter theo báo cáo chỉ áp dụng cấu hình thử. Chưa kiểm ánh xạ thực thi libffi khi giữ CFUNCTYPE tại server và collector. Xem src/manager.py 225–233,264–284,508–513, src/boundary.py 41–56,77, src/host.py 179–188 và src/bindings.py 51–84. Chưa chứng minh tập dlopen thực tế.

GAP-OBS-002 OPEN, M04/M12 PENDING. S2R_GAP_REGISTER.md 14,134 và S2R_MEASUREMENTS.md 16,24. DIAGNOSTIC_ONLY, G INDIRECT_CONDITIONAL, complete=false, common_loss_excluded=false. IMPLEMENTED_OFFLINE_ONLY giới hạn đúng phần có bằng chứng cũ. RUNTIME_NOT_APPROVED, NOT_YET_REAL_ROBOT_VALIDATED.

## Danh sách bàn giao

Commit gốc độc lập không có parent. W là mốc truy nguyên, không chuyển lịch sử W. Tám tệp từ W giữ đường dẫn tương đối. 128 tệp từ A đặt riêng dưới `external/s2r/`, gồm 53 tệp R2, 29 công cụ R2, 22 tệp kế thừa, 22 đầu vào chữ và 2 danh mục binding. Không giả tích hợp vào production. Sáu tệp hồ sơ ở `audit/s2r/`. Tổng 142 tệp theo danh sách. Chỉ biên nhận sau push mới xác nhận GitHub.

3.148 hàng kiểm kê, 1.012 SHA-256 riêng, 136 tệp chọn với 131 hash gốc riêng, 3.012 loại. Có đủ 136 theo manifest, 125 nguyên byte, 11 tệp đổi 77 vị trí. Không xác nhận mọi phiên bản ngoài tập đã ghim. Hai revision KIN lịch sử và pin PPO độc lập là giới hạn tham chiếu. Không lấy mã B2.3 hay PPO.

Số hàng theo gốc, không tính TOTAL. DP-06-R1 48, DP-08 72, DP-08-R1 96, DP-08-R2 142, DP-10 24, DP-10-R1 138, DP-13 75, DP-13-R1 78, DP-14 21, DP-15 82, DP-15-R1 192, DP-15-R2 131, DP-17 262, DP-17-R1 115, DP-19 157, DP-20 2, DP-21 264, DP-21-R1 303, DP-23 617, DP-23-R1 99, DP-23-R2 126, S2R-STORAGE-02 5, W 99.

## Cách đọc SOURCE_MANIFEST.tsv

Chỉ đếm BYTE_IDENTICAL, NORMALIZED và EXCLUDED. Ba hàng ABSENT_REFERENCE và TOTAL nằm ngoài kiểm kê. included là số nguồn có trong cây, không khẳng định trạng thái remote. Dấu gạch ngang chỉ trường không áp dụng hoặc không có dữ liệu. source_mode là quyền tại gốc, git_mode chỉ bảo toàn bit thực thi. Cột source_line_byte_column_placeholder liệt kê dòng và cột byte bắt đầu từ 1 trên bản gốc, cùng chuỗi thay thế. Giữ suffix khi không chứa thông tin riêng. Đây là bảng ánh xạ đã ẩn giá trị cũ.

Full diff chỉ có tại R1 `internal/exact.diff`, SHA-256 `ff5abae7802b8b6fa27afd9f07b1b0b0babe3eda8c7f2b90dc3ef83d64710560`. Biên nhận chi tiết `internal/mapping.json`, SHA-256 `6e4839b84301bc352be3e8449e50483f137f4e2b61a71374d3d603689b1b687d`. Không đưa hai tệp đó vào Git. Hash nguồn, hash bản sao và checksum hồ sơ có mục đích riêng. 11 tệp trên cây này không còn trùng byte với ứng viên đóng băng. Không dùng bản sao để thỏa binding hay để chạy.

Giới hạn kiểm kê gồm git ls-files, diff từ 6379185df56e7a97b9996c031189eb3e7dcebfc0, lịch sử S2R, nhóm giao diện, manifest các candidate, công cụ root, ops, bản thử và các phụ thuộc đã chỉ ra. Không đếm mọi log, cache, venv, output hay cả repository là source S2R. SHA-256 nguồn cùng nội dung có thể lặp. Không có quyền công bố suy ra từ bản trùng. Không kết luận scan tự động bảo đảm sạch bí mật.
