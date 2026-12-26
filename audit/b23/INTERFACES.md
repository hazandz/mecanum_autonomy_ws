# Đường lệnh, quan sát và thời gian

Đọc từ `source/ros2_ws/src/`. Các đường dẫn rút gọn của RL tính từ `mecanum_nav_rl/mecanum_nav_rl/`. Hợp đồng tham chiếu là Architecture và ACR Roadmap B L2 §§2–5,8. Mô tả trình tự của runner dựa trên đối chiếu riêng và hồ sơ trước đây, chỉ có thể kiểm từng phần trong cây này.

## Theo dấu một bước

1. Trong LOCAL_TRAINING, kiểm phiên, rào cản reset, tư thế, vận tốc, khoảng hở, contact, zero đã áp và độ mới của scan cùng odometry có nhiễu. Đọc `runtime_simulation/local_training_coordinator.py` và `local_training_ingress.py`. Chỉ mở POLICY sau xác nhận CONFIRM_OBSERVATION0 đúng phiên. BIND_PENDING_STEP gắn bước trước issuance.
2. `observations/encoder.py` nhận 81 float32 theo thứ tự 72 sector LiDAR chuẩn hóa, 3 LocalReference, 3 twist đo, 3 lệnh cuối đã phát. Tham chiếu cục bộ trong base_link dùng khoảng cách chuẩn hóa, sin và cos góc. Trong huấn luyện cục bộ, nguồn là mục tiêu kịch bản và odometry mô phỏng có nhiễu. Ground Truth chỉ ở biên mô phỏng ẩn cho bộ giả lập đo và logic nhiệm vụ được phép. Không cấp GT cho policy.
3. `actions/ppo_decoder.py` giải mã ba float32 trong [−1,1] theo vx, vy, wz. Giữ vy và phân biệt action, lệnh ứng viên, lệnh vật lý cuối. Đơn vị của twist là m/s, m/s, rad/s. Trong `safety/command_safety_core.py` và `runtime_safety/safety_supervisor_node.py`, SafetySupervisor là nơi duy nhất chọn và giới hạn lệnh. Input sai nguồn, phiên, frame hoặc quá hạn phải dẫn tới dừng theo hợp đồng.
4. `runtime_safety/final_twist_publisher_node.py` là nơi duy nhất phát /cmd_vel. Sau khi phát, receipt v2 mang instance, sequence và final_command. Ghép khóa phát với phiên, cấu hình, generation, epoch, bước và transition. Lịch sử policy dùng lệnh đã phát. Không dùng candidate hay zero do watchdog để thay receipt.
5. Tại `mecanum_sim_backend/src/backend_system.cpp`, phân biệt ACK dịch vụ, quan sát lệnh, quyền NEW/HELD tại setter và trạng thái đã áp. Receipt trùng đúng không gia hạn watchdog. Cùng khóa khác nội dung là lỗi. Khoảng trống sequence chặn nhận. Override zero độc lập làm mất hiệu lực khóa đã áp và không tự sinh receipt. Kiểm iteration và thời điểm đã áp trong SimulationContactState trước khi ghép ở ingress.
6. Chụp đầu vào tại cutoff, xét reward, termination và commit B1. Lỗi hạ tầng không tạo transition hoặc penalty. Đối chiếu bốn sổ policy_adapter_issued, policy_final_published, policy_backend_applied, b1_transition_committed theo khóa. Nhiều lần phát cho cùng issuance không tạo thêm bước. Xem `mecanum_nav_rl/test/b23_m3_verifier.py`.

## Đồng hồ và ACK

- Dùng ROS time cho dấu đo và tiến triển mô phỏng, steady/monotonic tại consumer cho tuổi nhận, timeout và watchdog. Chu kỳ danh nghĩa 0,10 s ROS. Reward dùng khoảng thời gian mô phỏng thực. Không dùng chênh lệch giữa hai miền đồng hồ làm độ trễ.
- Theo hợp đồng mô phỏng, Safety có chu kỳ 20 ms, TTL POLICY 200 ms, tuổi accepted và watchdog có hạn riêng 100 ms. Cửa sổ nhận 40 ms độc lập với độ mới B1. Scan, receipt B1 và lifecycle có hạn 500 ms, noisy và oracle 250 ms. Không áp các số này cho phần cứng.
- `mecanum_nav_rl_interfaces/srv/LocalTrainingBackendControl.srv` dùng schema 2. Kiểm revision, request_sequence, binding và rào cản. Token chỉ dùng cho đường mở. Không để thiếu token chặn đường đóng. ACK điều khiển không chứng minh chuyển động đo được. ACK cleanup cần đúng batch và hạn riêng.
- /scan dùng BEST_EFFORT, VOLATILE, độ sâu 5. /mecanum/local_training/safety_input dùng RELIABLE, VOLATILE, 10. /cmd_vel dùng RELIABLE, VOLATILE, 1. /mecanum/final_issued_command dùng RELIABLE, TRANSIENT_LOCAL, 1. /mecanum/local_training/backend_state dùng RELIABLE, VOLATILE, 50. Đây là đối chiếu tĩnh, chưa đo ROS graph.
