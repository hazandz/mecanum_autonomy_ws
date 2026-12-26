# PPO-C2-47-R1 · Báo cáo bàn giao · 26/12/2026

**DESIGN_REVIEW_WITH_BLOCKERS**. Giữ C46 **SUPPORTED_IN_THIS_PROSPECTIVE_SAMPLE**. **PRODUCTION_RUNTIME_NOT_APPROVED**.

## Phạm vi và quyết định

OFFLINE_DESIGN_REVIEW_ONLY, PPO, job 62dd95c09a6d48367daadcb4e6f97a8f qua bridge PID 98480, worker 144158. Duyệt do bridge thực thi, không có xác minh SHA/receipt R1 độc lập tại worker. C47 cũ 08d9e50d864b05296b018fc551cc50dc giữ STOPPED_PRECONDITION_FAILED, không chạy Phase 0 hay audit.

Owner nên xét duyệt riêng một gói tài liệu 0,5–1 ngày công đối chiếu với bàn giao B23/M2 và S2R đã ghim. Giữ B + Precision + Guard ở vai trò sinh ý định, chỉ SafetySupervisor chọn và giới hạn cuối, chỉ FinalTwistPublisher phát /cmd_vel. R1 có thể là chuẩn dự báo. Không công nhận tương đương đường lệnh 3D. Chưa cho phép viết adapter, chạy mô phỏng, huấn luyện, triển khai hoặc đóng GAP.

## Tệp, căn cứ và phát hiện

Xem REVIEW.md về phạm vi và phương pháp, C46_REFERENCE_LOCK.md về hash và bằng chứng, INTEGRATION_DESIGN.md về dữ liệu và quyền, RESIDUAL_RISK_AND_READINESS.md về 11 sự kiện, precision và hình học, DECISION_PACKET.md về gate và lộ trình. Tất cả trong /home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-47-R1-62dd95c09a6d48367daadcb4e6f97a8f/. Danh mục gốc trong pre.sha256, sources.sha256. Authority là DOCX và ACR Roadmap B theo đúng phạm vi. M1 và các báo cáo cũ chỉ là bằng chứng lịch sử.

40/40 đạt cổng chính và bổ sung trong mẫu 2D. Chỉ 17/40 có issued zero ≥1 s. Không suy ra đứng yên vật lý. 21 can thiệp tập trung G4, dư dự báo tối thiểu 0,043 mm và dư khe thực tối thiểu 8,503 mm ở hai lượt khác nhau. Chưa chứng minh tính khả thi đệ quy. Chênh lệch R1 với jerk và thời gian thực của B23, footprint, origin và lưới LiDAR, vùng dừng 0,92 m, ngữ nghĩa hold và bằng chứng timer zero độc lập còn phải xử lý. M2 tại snapshot đề xuất bảo toàn INHIBIT khi lỗi ghi và kiểm tra sổ. Chưa xác nhận closure hiện tại của upstream.

## Kiểm tra và kiểm toán

Đối chiếu SHA-256, XML, bảng số và nguồn không thực thi. C46 delivery 57/57, 176 pin trước/sau giống byte, 42 tham chiếu nguồn khớp. pre.sha256 và post.sha256 cùng digest 338e6cc25d3f3be52faa0a43f0d6ee8a673758c469f9b5bafe6dcc8a29916e20. Git detached e9e1cc0244e0026d36d6957ee98b175b567da573, tree 7d57d30f04de0df205b4934d970f1679a0ece19e. git status --short trống, git diff --check không lỗi. Không thay worktree.

Sau khóa, đúng một tiến trình kiểm toán Python -I -B, PID/SID 145217, cha 145216, session riêng, chặn mở ghi, gọi tiến trình con và mạng trong bộ kiểm. Cha lưu stdout thành AUDIT.json. 21 nhóm kiểm tra, không ghi nhận bất đồng. Mức độc lập theo tiến trình, cùng tác giả phép kiểm, không có người duyệt ngoài. Kiểm toán đọc Git từ preflight, worker đối chiếu Git lại sau đó. Không sửa thiết kế sau kiểm toán.

| Bảng SHA-256 | Digest |
|---|---|
|freeze.sha256|9a690c6d197b687ec70c5842289db33d7ae5c121898b88cc5afcb1268735c700|
|manifest.sha256|78f7795c0202a9cd5f905ebc082d836c1892d28f4c187c6c19bfb5bed4b860d0|
|audit.sha256|4b632c44312747ecb0fd96d2b07a89d1f4b556cc0745e17a85ba57d6d6cbcc36|

delivery.sha256 liệt kê các tệp còn lại, không tự băm chính nó. Kiểm bằng sha256sum -c delivery.sha256 tại thư mục bàn giao.

## Tài nguyên, việc không thực hiện và giới hạn

Tại mốc resources.json tính từ lúc worker khởi động là 860,06/2700 s, còn dự phòng cho bàn giao. CPU 0 cho các lệnh tính, một luồng tính, tiến trình đo riêng. Trống ban đầu 3.729.178.624 byte và 5.643.583 inode. samples.tsv có 189 mẫu từ giây 93 đến 848, khoảng cách lớn nhất 5 s, RSS cây lớn nhất quan sát 766.924 KiB/1.500 MiB, đĩa thấp nhất 3.640.712 KiB, inode 5.643.569. RSS riêng kiểm toán 29.492 KiB. Không đo liên tục trước mẫu đầu, giữa các mẫu hoặc sau audit. Có kiểm tra đơn lẻ lúc đầu và giao. Không giới hạn luồng nội bộ của bridge.

Bộ đếm /proc quan sát 8.839.168 write_bytes và 14.022.070 wchar tại mốc tài nguyên. Dùng giá trị lớn hơn để ước lượng thận trọng, cộng riêng dung lượng bằng chứng và 2 MiB dự phòng kết sổ. Hai bộ đếm chồng lấp, wchar gồm cả pipe. Không thể xác nhận tuyệt đối tổng ghi hạ tầng ngoài cây hoặc hoạt động ngắn giữa mẫu. Không có dấu hiệu vượt 24 MiB trong số đo. Không ghi trace hay checkpoint mới.

0 episode, 0 inference/pilot/replay/training, 0 sửa thuật toán, không đổi tham số hoặc code. Không build/test, ROS, Gazebo, Nav2, DDS, mạng, HIL, hardware, Git delivery, thay governance hoặc tạo job tiếp theo.

## PLAN_UPDATE_PROPOSAL

PPO-C2-47-R1 · detached PPO · base và commit hiện hành e9e1cc0244e0026d36d6957ee98b175b567da573 · không commit mới. Bằng chứng tham chiếu IMPLEMENTED_OFFLINE_ONLY trong phạm vi cũ. Thiết kế DRAFT/PENDING_USER_APPROVAL, RUNTIME_NOT_APPROVED. Đã đủ pin tham chiếu và đối chiếu tĩnh, còn chờ xác nhận B23/M2, S2R và quyết định Owner về giao diện. Đề nghị duyệt riêng bước tài liệu nêu trên. Không sửa plan hoặc ledger.
