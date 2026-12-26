# PPO-C2-48 · C48-06 · Quyết định trình Owner · 26/12/2026

**CONTRACT_REVIEW_BLOCKED** · DRAFT/PENDING_USER_APPROVAL · PRODUCTION_RUNTIME_NOT_APPROVED.

Đã xác định được giao diện để thảo luận. Xung đột ảnh hưởng trực tiếp đến nghĩa của lệnh hợp lệ và điều kiện cho phép phát, trước cả vấn đề chứng minh runtime. [DOC@867-877] đòi timer zero độc lập, chưa xác định được cơ chế tương ứng ở Final B23. [CFG@26-29] và [FIN@215-224] chưa cho cùng bằng chứng về tuổi accepted. [CORE@289-311] giữ jerk cứng, [SC19@831-853] có ngoại lệ theo profile chưa chứng minh áp dụng ở revision này. Guard R1 không bao phủ hai luật chỉ nhờ cùng scale. Không tự chọn bên, không gắn adapter. Vì vậy chưa đủ căn cứ cho verdict chỉ còn blocker runtime. Thiếu closure hiện hành khác với thiếu byte của đối tượng lịch sử. Xem điều kiện hiệu lực của verdict tại AUDIT.md và DELIVERY.md.

## Một phương án tối thiểu có điều kiện

Chỉ xem xét ranh giới dữ liệu của sim_train/LOCAL_TRAINING. Adapter được đề xuất thuộc mecanum_nav_rl, nhận bản sao bất biến của vector B1 đã kiểm và metadata hiệu lực cần thiết. Không cầm ingress, oracle hay object môi trường. Không thay schema, topic hoặc wire format.

1. B1 kiểm observation0, rồi mỗi cutoff chỉ chuyển (float32[81], ID schema/model/config, nguồn, thời điểm, session, lifecycle, scenario, khóa receipt). Tách bằng chứng ứng dụng và diagnostics khỏi feature. Điều kiện vào bao gồm đúng profile, cùng nguồn TF đã khóa, scan/noisy đồng bộ, receipt thực, health, chưa thu hồi. Không có đầu vào hợp lệ thì không mở POLICY.
2. Một nhánh candidate gồm B, Precision và Guard theo đúng thứ tự ONCE. Ghi phân biệt mu, action, đề nghị Precision, lựa chọn Guard, cận và lý do, rồi giải mã choice hợp lệ một lần. Dự báo R1 chỉ là giả thiết trong Guard để đối chiếu, không áp thêm _sweep lên lệnh. Không cho phép nhánh bỏ Guard, lấy B dự phòng, chiếu hành động sai hoặc cấp zero như thể đã chứng minh khả thi. Khi blocked, không tiếp tục cấp candidate và yêu cầu đường dừng có authority. Đây là nghĩa vụ đang chờ quyết định về thu hồi, không phải cơ chế đã triển khai.
3. Một CommandEnvelope POLICY cho bước đã ràng buộc. SafetySupervisor độc quyền kiểm và chọn, giữ giới hạn cứng của đúng profile có hiệu lực. FinalTwistPublisher độc quyền /cmd_vel, rồi receipt-v2. Native chỉ áp dụng qua receipt, giữ inhibit/watchdog độc lập, không chỉnh lại nội dung lệnh hợp lệ. B1 ghép đúng publication trước cutoff và proof sau cutoff như C48-02. Không tái phát để vá mất chứng cứ.
4. Khi STOP, revoke, stale, reset, emergency hoặc restart, chặn cấp mới, hủy hiệu lực latch/quyền cũ theo lifecycle, giữ bằng chứng phần đã phát và khoảng chưa biết. Zero khẩn cấp không đợi ramp thường. Không thể suy ra stop thực bằng cách adapter im lặng. Cần chứng minh thứ tự thu hồi cả NEW/HELD và zero khi mất worker. Lỗi hạ tầng kết thúc theo contract, không bịa transition/reward. Không thay đổi E-stop vật lý độc lập.

Hybrid chỉ là ranh giới loại trừ. Không bật Nav2 Controller Server hay FollowPath cạnh PPO trong Hybrid. Nav2 Planner vẫn là nguồn path Hybrid và baseline. Controller Server thuộc baseline. Thiết kế LOCAL này không cấp quyền mang checkpoint sang Hybrid hoặc deploy.

## Cổng phụ thuộc và chủ thể quyết định

|Cổng|Ai chịu trách nhiệm|Bằng chứng cần trình trước khi cân nhắc binding|
|---|---|---|
|D1 Quyền và thời gian|Owner kiến trúc và B23 safety/bringup|Chốt văn bản hiệu lực cho independent zero, điểm bắt đầu và thẩm quyền kiểm accepted 100 ms steady, TTL gốc, STOP/G/H và P0-1, thứ tự grant, publication, INHIBIT/APPLIED, lỗi interprocess và quyền dừng. H_2 còn draft. Không lấy automation làm Safety.|
|D2 Chuyển động|Owner L2 và B23|Xác định revision tích hợp, profile thực, phạm vi ngoại lệ §19, thời điểm S và điều kiện commit, làm tròn, phanh, phân biệt P/B/M. Chưa có quyền giảm jerk, bỏ kiểm hoặc đổi Dstop.|
|D3 Dự báo|PPO cùng B23|Chứng minh bao phủ trạng thái ẩn limiter và trễ, tình huống không còn phương án kế tiếp, mọi thành phần vy/yaw, tuổi dữ liệu và cutoff. Nếu không chứng minh được thì tiếp tục chặn. Không tự sửa Guard.|
|D4 Quan sát|S2R, PPO và chủ thể B1|Chốt nguồn, thứ tự, hash schema/model/normalizer, valid/invalid và vùng mù, extrinsic và sai số góc, biên float32, noise, identity, latch tick và mất mẫu. Nêu bằng chứng tách raw GT. Giữ P0-2/5/6 DP-23-R2 và GAP-OBS-002 mở. A01/A02 chỉ đo thụ động.|
|D5 Hình học và đánh giá|Chủ asset robot, B23, PPO và Owner tiêu chí|Đồng nhất mốc tọa độ, footprint quét, visibility, vật cản, contact, scenario, hold theo đo thật. Xác định có miền khả thi ngoài vùng dừng. Giữ nguyên 100 mm, 150 mm và trạng thái phụ 50 mm/1 s.|
|D6 Cấu hình tái lập|B23 và bringup|Khóa riêng revision ứng viên, bản cài, manifest, route /cmd_vel và receipt, graph authority, M2, F03, binary và reset. [H_1@72-92] ghi bảy binary thay đổi, cần tái lập trước quyền test/runtime liên quan. Theo snapshot lịch sử F03 OPEN/FAIL, W1 runtime UNKNOWN, 0/29 chính thức. Không xác nhận closure hiện tại, không dùng shadow.|

## Gói offline kế tiếp có điều kiện

Chỉ đề xuất Owner cân nhắc một gói tài liệu đối chiếu D1 và D2 sau khi xác định đúng nguồn có thẩm quyền. Đầu vào là quyết định có version cho hai P0, zero, tuổi accepted, profile L2 cùng pin source/asset hữu hiệu. Đầu ra tối thiểu là bảng sự kiện từ action qua S, P, B đến M và cutoff, quy tắc reject/stop cho từng sai lệch và một danh sách chứng minh còn thiếu theo D3–D6. Điều kiện chấp nhận tài liệu là mỗi trường có nguồn, đơn vị, clock, identity, owner, semantics lỗi và trích dẫn cùng revision. Nếu thiếu thì giữ BLOCKED. Không viết adapter, không mở test, không xin chạy tiếp, không tạo packet runtime, guard hoặc job mới.
