# MANUAL_SLAM: hai terminal Pi và viewer trên laptop

## Entry point ngắn cho workspace hiện tại

Các script trong `<workspace>/ros2_ws/scripts/` tự nạp ROS Jazzy, overlay đúng
workspace và (trên Pi) overlay YDLIDAR cùng venv `../venv`. Chúng không build,
không đổi `ROS_DOMAIN_ID`, không phát Joy/lệnh vận tốc. Profile bench chọn
`rmw_cyclonedds_cpp` cho tiến trình của cả ba entry point và công cụ lưu map;
cần gói `ros-jazzy-rmw-cyclonedds-cpp` trên cả hai máy. Venv được đưa vào
`PYTHONPATH` để cả console script có shebang Python hệ
thống cũng import được `rfc8785`. Các tiện ích dùng `/usr/bin/python3` của ROS
để giữ các gói apt như PyYAML, kể cả khi venv không bật system site-packages.
Thiếu môi trường/dependency thì dừng.
Profile hai máy hiện tại đã được đối chiếu ở domain 0. Script từ chối terminal
còn đặt domain khác trước khi tạo DDS participant; ví dụ chạy
`ROS_DOMAIN_ID=0 ./scripts/slam-rviz` nếu terminal cũ còn giữ domain 42.
Script không sửa biến môi trường của terminal. Bước kiểm tra graph chỉ đọc
được giới hạn 10 giây, rồi TERM/KILL sau thêm 2 giây nếu middleware còn mắc;
launch chưa được chạy khi bước này thất bại. Đây không phải thay đổi timeout
Joy, UART, watchdog hoặc bất kỳ safety gate nào.
Profile dùng discovery SUBNET mặc định, không XML Cyclone riêng và không
Discovery Server. Script từ chối override discovery chưa được đối chiếu.
Trước hardware trên Pi và trước viewer trên laptop, script đóng `ros2-daemon`
tra cứu graph của domain hiện tại để tránh giữ RMW của một phiên CLI cũ.
Đây không phải node hardware/control. Các lệnh ROS CLI chạy ngoài các script
cần cùng `ROS_DOMAIN_ID=0 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp` nếu muốn xem
đúng graph. Không trộn launch Fast DDS cũ với profile này.

Các lần đối chứng trên hotspot đã có cả kết quả đạt cửa sổ đo và kết quả
dừng do freshness. Việc chọn profile này không tự xác nhận đã sửa dứt điểm
lỗi mạng hoặc lỗi lưu trữ; dùng log/runtime report của đúng bản được chạy để
đánh giá, không dùng build/test offline làm bằng chứng vận hành ổn định.

Trước khi triển khai Pi phải đọc được filesystem và kiểm tra log kernel/I/O;
phải dừng hardware/mapping trước khi copy source hoặc build. Cần triển khai
cả thư mục `scripts/` và package bringup; build riêng trên mỗi kiến trúc máy,
không copy `install/` từ laptop sang Pi. Các lệnh dưới đây chưa phải bằng chứng
Pi đã được triển khai hoặc lưu trữ đã hết lỗi.

Một lần duy nhất, lưu **đúng các giá trị đang được dùng và đã hiệu chỉnh** vào
`~/slam_manual_ws/config/manual_slam_extrinsics.yaml`, dạng mapping YAML gồm
12 khóa `lidar_x`, `lidar_y`, `lidar_z`, `lidar_roll`, `lidar_pitch`,
`lidar_yaw`, `imu_x`, `imu_y`, `imu_z`, `imu_roll`, `imu_pitch`, `imu_yaw`.
Đơn vị m/rad. Không có giá trị mặc định: thiếu khóa, null, bool hoặc số không
hữu hạn đều bị từ chối. Không lấy CAD LiDAR `[-0.031765, 0, 0.140]` thay cho
extrinsic hardware chưa được đối chiếu. Có thể đặt `SLAM_EXTRINSICS` để chọn
file đã xác nhận khác; không thay đổi launch hardware gốc.

Pi, terminal 1:

```bash
~/slam_manual_ws/ros2_ws/scripts/slam-hardware
```

Pi, terminal 2:

```bash
~/slam_manual_ws/ros2_ws/scripts/slam-mapping
```

**Mapping tự gọi safety rearm và mapper enable sau khi gate đạt và Joy trung
tính. Sau đó gạt tay cầm có thể làm xe chạy.** Trước khi mở mapping, đặt xe ở
khu vực trống, tay cầm trung tính và sẵn sàng ngắt nguồn theo quy trình bench.
Các ngoại lệ watchdog/E-stop/tracking đã có trong ACR bench vẫn giữ nguyên;
không suy ra firmware đang cài hoặc tác dụng công tắc nguồn đã được xác minh.

Laptop:

```bash
~/mecanum_autonomy_ws_slam_test/ros2_ws/scripts/slam-rviz
```

Viewer chỉ chạy RViz và `robot_state_publisher`. Nó expand/kiểm tra Xacro từ
package `ROBOT_URDF_final_description` trên laptop, kiểm tra mesh tồn tại,
giữ nguyên hình học/scale/origin CAD, rồi tạo mô hình chỉ để xem trong bộ nhớ:
nhánh LiDAR rỗng bị loại, bốn khớp bánh cố định tại góc 0. Source Xacro không
đổi; không chạy `joint_state_publisher`. Bánh chưa quay theo encoder. RSP
chỉ phát TF tĩnh tới bốn bánh và camera; không phát `map`, `odom`,
`base_link`, `lidar_frame` hoặc `imu_link` làm child. Do đó hình thân xe đi
theo `base_link` thật, không tranh authority TF cảm biến của hardware trên Pi.
Đây là viewer riêng cho bench, không thay quyền sở hữu TF của profile chính thức.

RViz mở sẵn đúng ba display: `/map` Reliable/Transient Local, `/scan`
Best Effort/Volatile và `/robot_description` Reliable/Transient Local.
Fixed Frame `map`, nhìn từ trên xuống, camera theo `base_link`. QoS `/map`
cần được đối chiếu publisher SLAM đang chạy trên Pi; có topic đơn thuần
không chứng minh có dữ liệu hay TF mới. Không dùng `display.launch.py` đồng
thời với viewer này. Script dùng khóa mỗi vai trò và kiểm tra graph 2 giây để
từ chối stack trùng đã discover; đây không phải khóa độc quyền toàn DDS graph.

## Lưu occupancy map nháp trên Pi

Trong terminal Pi thứ ba, khi mapping còn hoạt động:

```bash
~/slam_manual_ws/ros2_ws/scripts/slam-save-map phong_khach_20261210_01
```

Script kiểm tra executable `nav2_map_server/map_saver_cli` ở máy đang chạy,
tạo độc quyền thư mục `~/maps/phong_khach_20261210_01/`, lưu `map.yaml` và
`map.pgm`, rồi xác nhận ảnh được YAML trỏ tới tồn tại trong cùng thư mục.
Tên đã có thì dừng, kể cả lần lưu trước thất bại. Output dở được giữ lại để
chẩn đoán; dùng tên mới cho lần thử tiếp theo. Không lưu pose graph để tiếp
tục SLAM. Các file này là bản xuất nháp theo yêu cầu bench; artifact navigation
chính thức vẫn phải được đưa vào `artifacts/maps/<map_id>` và qua quy trình
hash/review/approval riêng, không tự coi `~/maps` là source chuẩn của dự án.

## Dừng bình thường

Nhả tay cầm về trung tính, đợi xe dừng; lưu map trước khi đóng mapping.
`Ctrl-C` terminal 2 (mapping) để orchestrator yêu cầu disarm best-effort,
sau đó `Ctrl-C` terminal 1 (hardware). `Ctrl-C` terminal laptop để đóng viewer.
Không dựa vào việc mất SSH làm phương pháp dừng xe. Launcher có thể escalation
SIGTERM nếu tiến trình không thoát; đây không phải cam kết SIGINT-only.

## Tham chiếu launch trực tiếp

Hướng dẫn này mô tả luồng source/launch dành riêng cho MANUAL_SLAM bench. Nó
không phải xác nhận chạy thực tế hoặc thay thế công tắc nguồn tổng. Không tự
đặt các tọa độ cảm biến: dùng các giá trị lắp đặt đã được Owner xác nhận.

## Chuẩn bị workspace trên Pi

Build và cài các package ROS trong workspace theo quy trình triển khai hiện có.
Mỗi terminal mới cần source cùng môi trường:

```bash
source /opt/ros/jazzy/setup.bash
cd <workspace>/ros2_ws
source install/setup.bash
```

Không giả định đường dẫn workspace, thiết bị serial hoặc LiDAR trên laptop và
Pi giống nhau. Lệnh dưới đây yêu cầu cung cấp manifest bench, UART, YAML driver,
LiDAR port, EKF YAML và đầy đủ transform `base_link` tới `lidar_frame`/`imu_link`.

## Terminal 1: hardware MANUAL_SLAM

```bash
ros2 launch mecanum_nav_bringup manual_slam.launch.py \
  serial_device:=<UART_STM32> \
  hardware_manifest:=<MANIFEST_SLAM_BENCH> \
  ekf_params_file:=<EKF_YAML> \
  lidar_parameter_file:=<YDLIDAR_X3_YAML> \
  lidar_port:=<YDLIDAR_PORT> \
  lidar_x:=<MEASURED_VALUE> lidar_y:=<MEASURED_VALUE> lidar_z:=<MEASURED_VALUE> \
  lidar_roll:=<MEASURED_VALUE> lidar_pitch:=<MEASURED_VALUE> lidar_yaw:=<MEASURED_VALUE> \
  imu_x:=<MEASURED_VALUE> imu_y:=<MEASURED_VALUE> imu_z:=<MEASURED_VALUE> \
  imu_roll:=<MEASURED_VALUE> imu_pitch:=<MEASURED_VALUE> imu_yaw:=<MEASURED_VALUE>
```

Launch dùng joy autorepeat để mapper timeout có thể quan sát im lặng tay cầm;
LiDAR wrapper gọi driver X3 với YAML được truyền; BNO055 wrapper khóa
`connection_type=i2c` để không mở UART mặc định `/dev/ttyUSB0` trùng LiDAR,
và mặc định
`i2c_bus=1`, `i2c_addr=41`, `frame_id=imu_link`, 50 Hz và
`use_sim_time=false`. Nếu cấu hình Pi của Owner cần giá trị bus/address khác,
truyền argument tương ứng trong launch phần cứng. Không dùng giá trị transform
mẫu thay cho phép đo.

Giữ terminal 1 mở. Theo quan sát Pi do Owner cung cấp, BNO055 node `bno055`
phát IMU tại `/bno055/imu`; wrapper không remap topic này. Terminal 2 cần nhận
`/scan`, `/bno055/imu`, `/joy`,
`/mcu/heartbeat` và trạng thái `/mecanum/safety_lifecycle_state` từ tuyến này.

## Terminal 2: SLAM Toolbox và readiness gates

```bash
source /opt/ros/jazzy/setup.bash
cd <workspace>/ros2_ws
source install/setup.bash
ros2 launch mecanum_nav_bringup manual_slam_mapping.launch.py
```

Launch chạy `async_slam_toolbox_node` với cấu hình mapping async được cài trong
`mecanum_nav_bringup/config/manual_slam/mapper_params_online_async.yaml`. Nó
đợi SLAM Toolbox và `/safety_lifecycle` active, `/scan`, topic IMU và heartbeat còn
mới/healthy, cùng một mẫu `/joy` mới và trung tính. Sau đó launch gọi safety
rearm, xác nhận `motion_permitted`, kiểm tra lại Joy trung tính, gọi
`/manual_slam/enable` và đợi một mẫu Joy mới, còn hạn, vẫn trung tính để xác
nhận mapper đã thoát trạng thái chờ neutral. Không tạo Joy giả và không gửi
lệnh chuyển động. Chỉ chuyển động cần được người điều khiển gạt có chủ ý mới
tạo lệnh.

Mỗi service có timeout mặc định 10 giây, dependency có timeout 30 giây và toàn
bộ khởi động có timeout 120 giây. Có thể điều chỉnh qua launch arguments
`service_timeout_s`, `dependency_timeout_s`, `startup_timeout_s`,
`slam_params_file`, `imu_topic`, `slam_state_check_period_s`, `joy_max_age_s` và
`heartbeat_max_age_s`. `imu_topic` mặc định `/bno055/imu`; topic sai hoặc không
có dữ liệu sẽ timeout và thông báo tên topic đang chờ. Deadzone Joy cố định
0.12 bán kính để khớp mapper hiện tại.
Thông báo `waiting for ...` nêu dependency đang chờ; hết hạn hoặc service từ
chối sẽ đóng launch terminal 2 và không báo sẵn sàng.
Sau khi enable, coordinator tiếp tục theo dõi freshness của scan/IMU/Joy,
heartbeat, safety motion permission và lifecycle `/slam_toolbox` (kiểm tra định kỳ
0.5 giây). SLAM không còn ở `active` hoặc mất một dependency sẽ yêu cầu
software disarm rồi đóng launch terminal 2 với lý do cụ thể.

## Dừng

Nhấn `Ctrl-C` ở terminal 2. Orchestrator gọi `/manual_slam/disarm` best-effort
trước khi thoát; lỗi khi bridge/service đã dừng sẽ được in ra. Sau đó dừng
terminal 1 theo quy trình bench. Software disarm không thay thế công tắc nguồn
tổng và công tắc đó chưa được xác minh ngắt cả hai driver. E-stop auxiliary
vẫn được telemetry báo `UNKNOWN` theo cấu hình bench.

Đây chỉ là hướng dẫn khởi động offline. Không xác nhận UART/session trên Pi,
độc quyền publisher graph, watchdog thực, chuyển động, E-stop vật lý hoặc chất
lượng bản đồ.
