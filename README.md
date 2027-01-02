# Mecanum Nav2 DRL · PF03-R3-R1

**Demo nghiên cứu trên B23.** Dùng replay 2D và video camera Gazebo đã ghi. Live bị khóa ngoài job. Không khởi động robot thật.

## Xem demo trên B23

Dùng Bash từ gốc checkout, Python 3.12, PyQt5 5.15 và zstd có sẵn. Mở cửa sổ trên desktop bằng một lệnh.

```bash
scripts/demo_2d.sh --case fk00 --follow
```

**Xem 3D đã ghi** bằng VLC trên B23. Khung trái là camera thật của client Gazebo LITE R2 fk00. Khung phải được dựng lại từ chính phiên đó với CAD mới theo các mốc `capture.csv`. Camera có thể trễ so với clock. Video không mở server hoặc điều khiển góc nhìn.

```bash
vlc --play-and-exit "$HOME/codex-artifacts/B23/PROJECT-FINALIZATION/PF03-R3-R1/70da71a99d5d1438265d87c0f6af1fc6/Gazebo-R2-CAD-fk00.mp4"
```

**REPLAY_ORIGINAL** phát lại bản ghi Gazebo LITE FINAL48 trên mặt phẳng. Không nạp actor, chạy vật lý hay phát lệnh. Chọn cảnh rồi nhấn **Bắt đầu**. **Tạm dừng** cho phép tua và lưu ảnh. **Tiếp tục** phát từ mốc hiện tại. **Đặt lại** quay về đầu. Tốc độ 0,25× đến 4× chỉ đổi nhịp hiển thị, có thể chậm trên máy bận. **Bám xe** phóng gần, giữ trục world, có cảnh báo khi đích ngoài khung. Bỏ chọn để xem đường đi và đích. **Toàn cảnh** mở rộng tới phòng 8 × 8 m. **Biên va chạm** bật nét đứt xanh lục 0,40 × 0,28 m, tách khỏi hình CAD. Dùng Tab và Space để điều khiển bằng bàn phím.

- Chọn fk00…fk47. Cảnh trống từ fk00, tĩnh từ fk16, vòng tránh rộng từ fk32. Giữ tên gốc open/static/wide của blind.json và scenes.csv. Trường đầu của case trong cases.json là nhãn runner open cho cả 48 cảnh. Giao diện đối chiếu ID, epoch, seed, hộp, bias, start và goal gốc. Không có ID bypass riêng. Từ chối đổi pose hoặc frame vì chưa có contract cho ca mới.
- Vùng trái hiển thị pose world từ dữ liệu chấm, ảnh CAD xoay theo yaw, đích bán kính 5 cm, đường đã đi và tia Direct360 tại lidar_frame lệch −0,031765 m theo x thân. Tia thiếu/ngoài miền không được vẽ hoặc tính là vùng trống. Vòng 0,35 m lấy từ sensor.assemble của BASIC để tham chiếu hình học, không phải giới hạn dừng của LITE hoặc robot thật.
- Bên phải có thời gian SIM gốc, bước hiển thị từ 0, khoảng cách, FK đo và lệnh trước đã phát (vx, vy, wz trong base_link). Xanh lam là FK tại obs, cam nét đứt là cmd.u tại obs.issued. Trường trống hiện dấu gạch. Mốc cuối dùng fk và outcome, không có observation mới. Không dùng zero shutdown thế chỗ. Reward không có trong luồng này. Đồ thị và CSV dùng mẫu 100 ms, không chứa mọi tick vật lý. Chỉ hiển thị kết quả T5 và giữ theo bản ghi.
- Chỉ có tailFK CP1792. Kiểm hash trước khi mở. Nếu INVALID, kiểm tra đường dẫn, tệp gốc và thông báo lỗi. Không tự lấp dữ liệu hoặc chạy lại. CSV chứa vận tốc m/s và rad/s, thời gian ns. Nút xuất tạo thư mục mới gồm snapshot.png, plots.png cuối trace, data.csv và source.json. Giữ video ở máy cục bộ.

Xuất ngoại tuyến không cần màn hình. Đích phải chưa tồn tại. Thêm `--video` khi OpenCV có encoder mp4v để lưu replay.mp4 10 hình/s. Ảnh và video xuất ở 2240 × 1312. Dùng `--full` để xem toàn phòng hoặc `--follow` để bám xe. Thêm `--outline` để bật biên.

```bash
scripts/demo_2d.sh --case fk16 --frame 205 --export "$HOME/pf03-fk16"
```

### Khôi phục bản ghi

Mặc định đọc `~/codex-artifacts/B23/LITE-3D-EVAL/b2edc5a85bd275c9063baeecced31425/<id>/`. Trace nằm ngoài Git. Nếu chỉ có ZIP, kiểm SHA256 của TAILFK48.zip là `0e236676d231f45e032e82aaa855d9232f715f35b397a73c4ace8a27c0697243` theo PACKAGE_INDEX.json trước khi lấy đúng hai member. Ví dụ với fk32 trong thư mục mới, script tự kiểm SHA256 theo [chỉ mục](demo/traces.csv) trước khi giải nén luồng zstd. Có thể thay fk32 bằng đúng một ID khác ở cả ba vị trí.

```bash
Z="$HOME/codex-artifacts/B23/TAILFK48-FINAL-DELIVERY/b920350afe0ceca16a5fb5c80f71bfc7/TAILFK48.zip"
D="$(mktemp -d)"
unzip -n "$Z" results/FINAL48/fk32/{trajectory.csv.zst,samples.jsonl.zst} -d "$D"
scripts/demo_2d.sh --root "$D/results/FINAL48" --case fk32
```

### Nguồn hình xe và cách dựng lại

`demo/build_cad.py` kiểm `demo/frozen.sha256`, đọc bảy visual của `research/gazebo_lite/session/model.urdf` (SHA256 `acc37b1defde9f6583ef7ce91762b9356f1149fc4e93823b4a80f61814b1ca51`) và bảy STL của Owner trong `ros2_ws/src/ROBOT_URDF_final_description/meshes/`. Đã đối chiếu với `SOURCE_MAP.csv` và URDF fk00 của FINAL48 trên B23. Áp scale, origin của visual rồi joint tại góc 0. `demo/cad_depth.cc` giữ mặt trên cùng theo Z, dùng màu vật liệu, chiếu sáng và tạo ảnh RGBA 1536². Độ rộng 0,44 m là khung ảnh kể cả lề trong suốt. Tâm là base_link, +X sang phải, +Y lên trên, yaw dương ngược chiều kim đồng hồ. Bánh giữ góc quay tĩnh. Không suy kích thước va chạm hoặc gốc đo từ ảnh.

Dựng ngoại tuyến bằng g++, NumPy, SciPy và Pillow trên B23. Không cần dựng lại để trình chiếu. SHA256 ảnh `e9a03dca0741441b56d94fa993de396783593c76c55782a7b191edf5f0678ba1`.

```bash
OUT="$(mktemp -d)"
OPENBLAS_NUM_THREADS=1 python3 -B -m demo.build_cad "$OUT/cad.png"
cmp demo/cad.png "$OUT/cad.png"
sha256sum -c demo/frozen.sha256 --quiet
sha256sum -c research/model.sha256 --quiet
QT_QPA_PLATFORM=offscreen python3 -B -m unittest -v demo.test_demo demo.test_session demo.test_cad
```

### Quyền và giới hạn

- `scripts/demo_2d.sh --list` in các cặp start/goal gốc theo world. Replay có 48 cảnh. Model duy nhất là tailFK CP1792. Dữ liệu cảnh, seed và hình học đã ghim, chưa có contract kiểm tính hợp lệ của tọa độ mới. BASIC chỉ ghép preset không có block đã đối chiếu. Không chuyển ngầm preset có vật cản sang BASIC.
- Trong đúng cây tiến trình Bridge PF03-R3-R1 có một lượt kiểm BASIC fk00, seed 671200000, epoch 1, guard chỉ dùng một lần. Lệnh đã dùng là `scripts/demo_2d.sh --live --case fk00 --show`. Đặt lại trong replay chỉ tua về đầu. Lượt live không tự cấp lại khi Reset, đóng hoặc lỗi. Xem bản ghi trong thư mục job tại `pf03-99b413e7f95ec03cccb8d4fbff963581/research/gazebo_lite/fk00/basic.mp4`.
- `scripts/demo_3d.sh` là điểm vào live, bị chặn. `research/gazebo_lite/session/launch.inc` dùng ROS và ros_gz trong mạng riêng, cần giải quyết ACR Roadmap B §21.2. §21.3, §23.3 và AGENTS §7.3 vẫn giữ cổng từng phiên. Không có quyền chạy trực tiếp sau job, không có cờ mở khóa. Không dùng dữ liệu phiên trước như quyền mới.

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
- `research/gazebo_lite/session/live.py` vẫn khóa chạy trực tiếp. `demo/lite.py` đối chiếu SOURCE_MAP, run.lock và fresh.lock, dùng monitor, runner và model gốc với bản riêng cho định danh và observer. Xem `controlled.diff` ở từng lượt. Chỉ có một server wp06_scan_probe_world. Gazebo Transport dùng /cmd_vel trong partition riêng. Runner kiểm không có endpoint ROS trên topic này.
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

Offline checks and replay run independently of the job-scoped simulation. From the repository root, verify the six frozen files with `sha256sum -c research/model.sha256` and run `python3 -B research/check_backend.py -v`. The test uses the CPU, compares 138 saved actor outputs byte for byte and checks the Direct360 encoder with synthetic inputs. No episode is started. Use the build commands above for Jazzy, host CTest and the ARM cross-compiler. The optional native build only produces shared libraries.

The historical training and trace review scripts ending in .src preserve research code for inspection. They depend on historical inputs and are not standalone launchers. The Git tree includes the frozen actor and simulation source. It excludes old weights, recording streams, the original job monitor and runtime approvals. RUNTIME_NOT_APPROVED. Manual SLAM and hardware remain disabled. The historical SIM results do not establish robustness, sim-to-real transfer or operational readiness.
