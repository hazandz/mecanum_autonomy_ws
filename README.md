# Mecanum Nav2 DRL · PF-02

**Chỉ kiểm thử ngoại tuyến · SIM research only · No hardware launch.** Bản nguồn này tách hệ thống chính thức khỏi Python 2D, Gazebo LITE và chẩn đoán S2R. PF-03 mới phụ trách UI. Không có quyền chạy ROS, Gazebo, training, HIL hay robot thật từ bản bàn giao này.

## Bắt đầu từ checkout

Từ thư mục gốc, dùng Bash, Ubuntu 24.04, Python 3.12.3 và các thư viện đã cài. Lệnh dưới đây không tải dữ liệu. Model nằm trong Git, không cần ZIP hay Git LFS.

```bash
sha256sum -c research/model.sha256
python3 -B research/check_backend.py -v
```

### Python 2D

`python3 -B research/check_backend.py Backend.test_schema Backend.test_reward Backend.test_frozen` kiểm lớp Gymnasium, observation tổng hợp, reward và vector actor. Trong tiến trình riêng có `research/ppo2d` trên PYTHONPATH, dùng `fixture_env.Fixture(branch='C')` để xem hai space. Không tự reset hoặc step. Nguồn vật lý, lidar, sensor, settling, limiter và môi trường là các tệp BASIC nguyên byte. Thư mục training chứa bản đọc .src cho mô hình, huấn luyện, curriculum, seed, đánh giá và kiểm tra lịch sử. Không chạy các tệp này. Không có checkpoint tổ tiên, RNG hay môi trường để tái huấn luyện từ đầu.

### Gazebo LITE

`python3 -B research/check_backend.py Backend.test_lite_sources Backend.test_control Backend.test_actor_pipe` kiểm nguồn phiên, 48 cấu hình, động học, ABI B, giới hạn và ống dữ liệu actor. Build bảy thư viện bằng `bash research/gazebo_lite/native/build.sh "$OUT/plugins"` sau khi đặt OUT như bên dưới. Cần Jazzy, gz-sim8 8.11.0, gz-plugin2, gz-common5, gz-transport13, gz-msgs10, gz-rendering8-ogre2, OGRE-Next, VTK 9.1, pkg-config và g++.

- Điểm đọc của PF-03 là research/gazebo_lite/cases.json. Mỗi id fk00…fk47 liên kết seed, case (cảnh, epoch, start, goal, hộp), bias và tệp trong worlds. session chứa model.urdf dùng bảy mesh của ROBOT_URDF_final_description, template launch.inc, control.inc, quan sát, nhận lệnh, chấm và đóng phiên. Dữ liệu theo phiên được biểu diễn trong cases.json thay vì giữ 48 thư mục chạy. SDF giữ tiền tố gz: của nguồn.
- live.py bị khóa trước mọi import runtime. Một phiên sau này cần cấp quyền riêng, cô lập GZ_PARTITION và ROS, binding model, plugin, seed.json, boxes.sdf, case.json, bias.json, monitor, guard và teardown riêng. Không có guard hoặc lệnh cấp quyền trong candidate. Đây là wp06_scan_probe_world / Direct360, không dùng launcher tugbot_depot. Gazebo Transport nội bộ dùng /cmd_vel trong partition, runner kiểm không có endpoint ROS trên topic này.
- Chỉ có một actor. `panel/actor.py tailFK` là giao thức pipe cho fixture, trả OK lúc sẵn sàng, nhận đúng 324 byte float32 little-endian rồi trả 36 byte gồm mean, action đã clip, đích Q23 int32. Không đưa GT vào pipe. Kiểm chứng bằng test_actor_pipe, không truyền lệnh ra robot.

### Model và hợp đồng

artifacts/models/tailfk lưu ref, inference, COMPLETE, manifest, state và weights.pt (89.810 byte). Chỉ nạp weights_only trên CPU sau khi kiểm hash. Trường path trong metadata gốc là định danh lịch sử, loader dùng đường dẫn tương đối trong checkout. Nếu mất tệp, khôi phục đúng cây này từ commit candidate đã xác minh hoặc các member model/ trong TAILFK48.zip của job b920350afe0ceca16a5fb5c80f71bfc7. Kiểm research/model.sha256 trước khi nạp. Không dùng model ở nhánh ppo ngày 26/12.

- CP1792, lineage 396272, 27 tensor và 108 pin nguồn. Curve giữ [0.188, 0.035, 9, 0.015, 0.014, 4].
- Research dùng 81 float32. 72 ô góc min-pool chuẩn hóa theo 8 m, goal cố định trong odom mã hóa d/10 có chặn, sin và cos trong hệ thân, twist FK đo được và lệnh thực phát trước đó. Hai bộ ba theo thứ tự vx, vy, wz trong base_link, đơn vị m/s, m/s, rad/s, chuẩn hóa theo U=(0.25,0.20,0.80). Nhịp vật lý/lệnh/quan sát là 10/20/100 ms. Lệnh trước là mẫu 80 ms, reset zero. Tách actor, giải mã Q23, limiter và receipt. ABI B chỉ chặn biểu diễn sau kiểm miền. C_op SIM=(0.249400,0.199275,0.250000). Không dùng tham số này cho robot thật.
- Trong đường chính thức, SafetySupervisor chọn và giới hạn, FinalTwistPublisher độc quyền ROS /cmd_vel, lệnh trước lấy từ receipt cuối. Giữ B1, B2.1, B2.2 và Nav2 baseline tại ros2_ws/src. Không thay TF, reward hay quyền runtime. Xem [chuẩn bị SLAM](ros2_ws/src/mecanum_nav_bringup/README_MANUAL_SLAM.md), [UART](ros2_ws/src/mecanum_base_bridge/README.md) và [STM32](firmware_STM32/README.md).

## Build và kiểm thử không khởi động node

Đã dùng NumPy 1.26.4, Torch 2.13.0+cu130 trên CPU như log ACTUAL, Gymnasium 1.3.0, pytest 7.4.4, pydantic 2.10.6, PyYAML 6.0.1, rfc8785 0.1.4 và pyserial 3.5. Môi trường train lịch sử ghim Gymnasium 1.2.0, Torch 2.7.1+cpu, SB3 2.7.0. Không coi các phiên bản này là tương đương để train. Dùng môi trường đã có các dependency trên và ROS 2 Jazzy. Cần đặt ARM tới arm-none-eabi-gcc của GNU Tools for STM32 14.3.1.

```bash
export OUT="$(mktemp -d)"
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export CMAKE_BUILD_PARALLEL_LEVEL=2 MAKEFLAGS=-j2
source /opt/ros/jazzy/setup.bash
colcon --log-base "$OUT/log" build --base-paths ros2_ws/src \
  --build-base "$OUT/build" --install-base "$OUT/install" --executor sequential \
  --packages-up-to mecanum_nav_rl_interfaces mecanum_base_bridge mecanum_nav_rl \
  mecanum_nav_bringup mecanum_sim_backend ROBOT_URDF_final_description \
  --cmake-args -DBUILD_TESTING=ON
source "$OUT/install/local_setup.bash"
ctest --test-dir "$OUT/build/mecanum_sim_backend" --output-on-failure
cmake -S firmware_STM32 -B "$OUT/host" -DCMAKE_BUILD_TYPE=Debug
cmake --build "$OUT/host" -j2
ASAN_OPTIONS=detect_leaks=0 ctest --test-dir "$OUT/host" --output-on-failure
cmake -S firmware_STM32 -B "$OUT/arm" -DSTM32_ARM_BUILD=ON \
  -DCMAKE_BUILD_TYPE=MinSizeRel -DCMAKE_C_COMPILER="${ARM:?}" -DCMAKE_ASM_COMPILER="$ARM" \
  -DMECANUM_HARDWARE_MANIFEST="$PWD/firmware_STM32/Test/wp07/hardware_manifest.yaml"
cmake --build "$OUT/arm" -j2
PYTHONPATH="$PWD/ros2_ws/src/mecanum_base_bridge:$PWD/research/ppo2d:$PYTHONPATH" \
  python3 -m pytest -p no:cacheprovider -q research/s2r_offline
```

S2R kiểm bản ghi bằng verify_record và Observer, loại đứt sequence, byte dư, sai boot/epoch, lỗi tick và timestamp. X3 chọn min cùng ô, để trống ô thiếu. verify81 chỉ xử lý fixture tổng hợp. Chưa có 81D thật đủ điều kiện (lịch sử 0/2.903). U6 CLOSED chỉ về telemetry. S1_INCOMPLETE, POWERED_MOTION_BLOCKED, E-stop UNKNOWN, RUNTIME_NOT_APPROVED, NOT_YET_REAL_ROBOT_VALIDATED.

## Giới hạn bằng chứng

[Chỉ mục nguồn](research/SOURCE_SELECTION.csv) liên kết các đường dẫn đã chọn với Git hoặc gói đã niêm phong. Mốc tích hợp ae21f114. Kết quả cũ của BASIC 48/48, robustness 45/48 FAIL, X3 fault 144/144 bị chặn trước actor, MATCHED 28 T5 và 20 INVALID, strict parity FAIL 0/7. FINAL48 nghiên cứu SIM có 48 T5, 48 giữ thêm 3 s, 32/32 vòng tránh, 0 va chạm theo OR và hở tối thiểu 166,5403 mm. PF-02 không chạy lại các phiên. ZIP là VERIFIED_PARTIAL_HISTORY, 354 luồng raw lịch sử vẫn ở nơi lưu gốc. Không nâng B2.3, 29 ca, HIL hay Gate.

## English quick start

This candidate is for offline development. From the repository root, verify the six frozen files with `sha256sum -c research/model.sha256` and run `python3 -B research/check_backend.py -v`. The test uses the CPU, compares 138 saved actor outputs byte for byte and checks the Direct360 encoder with synthetic inputs. No episode is started. Use the build commands above for Jazzy, host CTest and the ARM cross-compiler. The optional native build only produces shared libraries.

The historical training and trace review scripts ending in .src preserve research code for inspection. They depend on historical inputs and are not standalone launchers. The Git tree includes the frozen actor and simulation source. It excludes old weights, recording streams, the original job monitor and runtime approvals. Manual SLAM, hardware and live LITE launch remain disabled. The historical SIM results do not establish robustness, sim-to-real transfer or operational readiness.
