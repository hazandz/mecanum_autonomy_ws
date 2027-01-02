# Trình diễn PPO trên B23

## Trực tiếp PPO · ứng viên chờ kích hoạt

Chỉ mở từ desktop cục bộ của laptop B23 tại /opt/pf03-r2/root/app sau khi cài đặt và kích hoạt riêng. Khi quyền còn khóa, **Bắt đầu** sẽ bị từ chối. Hai lệnh phát lại ở phần sau vẫn dùng được.

| Môi trường | Lệnh |
| --- | --- |
| BASIC Python 2D | `./scripts/live_2d.sh` |
| Gazebo Harmonic 3D | `./scripts/live_3d.sh` |

Thêm `--help` để xem trợ giúp. Phiên cần logind đồ họa cục bộ và dịch vụ issuer do quản trị viên cài bằng UID riêng. Mỗi lần Bắt đầu sẽ kiểm lại GitHub và ảnh chỉ đọc, có thể mất thời gian. Không chạy từ bản sao tự sửa. R2 đề xuất cài BASIC riêng với Python 3.12, Torch và Gymnasium theo tập basic.sha256. Chỉ khi có quyết định và ảnh riêng bao phủ cả hai đích mới xét thêm Jazzy, gz-sim 8.11, gz-gui 8.4 và Xvfb riêng cho 3D. Nhánh và đường dẫn R1 không cấp quyền R2. Không nạp site người dùng. Chưa có ảnh đã kiểm toán hay quyền chạy.

Dịch vụ chỉ nhận UID 1000 trong đúng scope logind đồ họa đang hoạt động, chưa khóa, seat0. Terminal dưới user@1000.service sẽ bị từ chối dù có DISPLAY. Client không đáng tin cậy. UID và phiên không chứng minh thao tác của con người. Dịch vụ chọn lệnh cố định và dữ liệu từ preset. ACK chỉ xác nhận digest. Chưa có bằng chứng bản cài.

1. Chọn **fk00** phòng trống, **fk16** hộp tĩnh hoặc **fk44** vòng tránh. Từng cảnh dùng seed, góc, độ lệch, điểm đầu và đích cố định. Xem **Chi tiết** để kiểm tọa độ theo mét trong world và góc radian. Không có nhập tọa độ tự do.
2. Nhấn **Bắt đầu**. Bản đồ luôn hiển thị đủ phòng. Trong 3D, cửa sổ chính hiển thị điểm ảnh RGBA 720×720 từ gz-gui chạy trên Xvfb riêng, cửa sổ Qt phụ hiển thị số đo và điều khiển. Tím là đầu, đỏ là đích, xanh lá là đường đã đi, xanh lam là tia hợp lệ. Vòng đánh dấu trong Gazebo có bán kính 12 cm để dễ nhìn. Ngưỡng chấm T5 vẫn là 50 mm.
3. **Tạm dừng** có hiệu lực khi hiện “Đã tạm dừng”, sau bước đang thực hiện. **Tiếp tục** giữ nguyên thế giới. Tốc độ 0,25–4× đặt trần nhịp giao diện, không thay đổi bước 100/20/10 ms. **Dừng** kết thúc lượt. **Đặt lại** đóng lượt và trở về lựa chọn đầu cảnh. Chỉ Bắt đầu mới xin lượt kỹ thuật tiếp theo.
4. Dùng **Xuất** khi tạm dừng hoặc kết thúc. Ảnh Gazebo lấy từ bộ đệm của cửa sổ xem khi tạm dừng. Bản xuất thuộc `~/codex-artifacts/B23/PROJECT-FINALIZATION/DEMO_NEW/<id>/`. Video 10 Hz chỉ có khi mọi mẫu cách nhau 100 ms. Mốc lẻ được bảo toàn trong CSV và `terminal.json`.
5. Dữ liệu gốc chỉ đọc với người trình diễn, dưới `/var/lib/mecanum-presentation/DEMO_NEW/<id>/`. Xem `binding.json`, `session.log` và `research/gazebo_lite/<cảnh>/`. Phân biệt `frames.jsonl` theo bước với sự kiện cuối ở `events.jsonl` và `terminal.json` khi có. Trace 2D ghi giây tiếp xúc, tick vật lý và tick logic. LITE lưu thời điểm cặp tiếp xúc và pose tại biên kết thúc. Không bổ sung scan tại biên không đo.

BASIC dùng Env, reward và T5 gốc, không xác nhận giữ thêm 3 giây. LITE lịch sử dùng ROS, ros_gz, Direct360, MecanumDrive và VelocityControl thân trong mạng riêng, với kiểm T5 và giữ thêm 3 s. LITE không tương đương vật lý tiếp xúc bánh nghiêm ngặt, không thuộc RESEARCH_GZ3D_LITE_V1. Đo FK, quét, tiếp xúc và đáp ứng cơ cấu khác nhau nên quỹ đạo hai môi trường có thể khác. Không dùng DEMO_NEW để mở rộng FINAL48 hay suy ra kết quả phần cứng.

Quyền PRESENTATION_SIM_V1 chỉ có hiệu lực sau kiểm toán độc lập, quyết định Owner, FF đã xác minh và cấp biên nhận quản trị cho laptop. Chưa có biên nhận khi bàn giao. Để khóa ngay mọi Bắt đầu mới, Owner dùng lệnh sau trên B23. Ứng dụng đang chạy sẽ dừng khi phát hiện thu hồi. Thu hồi bền bằng cách vô hiệu hóa biên nhận trong quy trình quản trị riêng.

```bash
touch /var/lib/mecanum-presentation/stop/REVOKED
```

## Phát lại FINAL48 trên B23

Từ thư mục gốc của worktree PF03-R6-R2 trên máy chứa bản ghi, chọn một lệnh.

| Góc nhìn | Lệnh |
| --- | --- |
| Bản đồ 2D | `./scripts/demo_2d.sh` |
| Dựng lại 3D | `./scripts/replay_3d.sh` |

Trình xem đọc dữ liệu đã ghi của PPO tailFK (CP1792, lineage 396272). Khi phát lại, trình xem không chạy actor, vật lý hay Gazebo. Nhãn **Phát lại FINAL48** đi cùng cửa sổ và ảnh xuất.

Nhấn **Phát** hoặc **Space** để bắt đầu, tạm dừng hoặc tiếp tục. Mặc định là **fk44**. Xe vòng qua đầu khối màu cam. Đổi góc nhìn trong cửa sổ để xem cùng một mốc. Thử `--case fk30` cho vật cản tĩnh hoặc `--case fk00` cho phòng trống. Danh sách gồm fk00…fk47. Đổi cảnh đưa thời gian về đầu cảnh mới.

- **M** trở về toàn cảnh, **F** bám xe, **R** đặt lại thời gian. Dùng Tab để chọn điều khiển. Khi tạm dừng, dùng mũi tên trên thanh thời gian để xem từng mẫu. Tốc độ 0,25–4× chỉ đổi lịch vẽ. Máy chậm có thể phát chậm hơn mức chọn.
- **D** mở chi tiết khi dừng, gồm yaw, vận tốc, đồ thị và 81 số đã ghi. Đóng bằng Esc. Mẫu kết thúc không có quan sát 81D hay lệnh trước.
- **Xuất → PNG và CSV** lưu ảnh hiện tại, đồ thị cuối, dữ liệu cả cảnh và nguồn. **Xuất → Video MP4** lưu thêm toàn lượt ở 10 hình/s. Dùng thư mục mới. Ví dụ xuất không cần màn hình, chỉ số khung bắt đầu ở 0.

```bash
./scripts/demo_2d.sh --frame 120 --export /tmp/fk44-map-2d --video
./scripts/replay_3d.sh --frame 120 --export /tmp/fk44-map-3d --video
```

Cần Python 3.12, PyQt5, NumPy, SciPy, zstd, thêm g++ và Pillow cho 3D, OpenCV cho MP4. Mã 3D biên dịch bộ vẽ nhỏ vào thư mục tạm khi mở lần đầu. Nguồn mặc định là `~/codex-artifacts/B23/LITE-3D-EVAL/b2edc5a85bd275c9063baeecced31425`. Có thể dùng `--root` trỏ tới cây FINAL48 đã khôi phục với đúng SHA-256, chứa các thư mục fkNN với `samples.jsonl.zst` và `trajectory.csv.zst`. Git chỉ chứa chỉ mục và mã nguồn. Sai hash hoặc thiếu mốc thì không phát.

## Đọc hình

- Ô lớn 1 m, ô nhỏ 0,5 m. Miền trong tường 8 × 8 m trên mặt sàn SDF. Bốn tường cao 1 m, dày 0,1 m. Hộp duy nhất của fk44 rộng 0,257577 m, dài 1,156540 m, cao 1 m. Góc 3D chiếu trực giao, thước theo tỷ lệ mặt phẳng ảnh. Màu, độ trong suốt tường gần, lưới và nhãn do trình xem thêm.
- Tím là điểm xuất phát của kịch bản. Xanh lá là các vị trí tâm xe đã ghi đến hiện tại, lấy mỗi 100 ms. Đỏ là đích với vòng bán kính 50 mm trên sàn. Nhãn và chấm giúp định vị, kích thước chữ và chấm tính theo màn hình. Vào vòng chưa đủ đạt T5. Kết quả lấy từ sự kiện T5 và outcome, gồm bước giữ thêm 3 s. Trước outcome, giao diện ghi “Chưa có kết quả va chạm” và ô va chạm CSV để trống. Chỉ hiển thị “Có va chạm” hoặc “Không va chạm” theo giá trị đã ghi ở outcome. Đồng hồ phát tính từ mẫu đầu. Chi tiết và CSV giữ thời gian SIM gốc.
- Xanh lam biểu diễn Direct360 tại thời điểm của pose. Gốc trong base_link là (-0,031765, 0, 0,140) m. Dùng quaternion gốc, góc nguyên từ −180° đến 179° theo Direct.cc. Chỉ tô giữa hai tia liền kề hợp lệ với chênh lệch dưới 0,18 m khi tam giác không cắt hộp. Tia xuyên khối bị loại. Vùng không tô có thể bị che, thiếu dữ liệu hoặc ngắt ở biên. Không dùng lớp này để xác nhận khoảng trống đi được.
- 2D dùng CAD R3-R1 xoay theo yaw. 3D chiếu bảy visual STL theo URDF với bộ đệm chiều sâu và pose thân đã ghi, giữ góc khớp hình minh họa ở 0. Không mô phỏng quay bánh. Toàn cảnh giữ cùng tỷ lệ trên hai trục nên có khoảng trống hai bên trên màn hình rộng. Dùng **F** để xem gần. Khi tâm xe trùng mốc, thân xe có thể che chấm hoặc vòng trên sàn. Nhãn đặt lệch và đường dẫn chỉ vào vị trí gốc. Đường đi, mốc và biên 40 × 28 cm tùy chọn là lớp chú thích. Hình dựng lại không phải phim camera Gazebo hay phiên chạy mới.

## Đối chiếu với R4

Mốc gốc là `eee74f9ca2af4c02b79bdb31eded5d1a5e3921cd`. Tại B23, thư mục `~/codex-artifacts/B23/PF03-R5/ee32c6d26f1d9e808cdee4846e2abd32/` chứa ảnh cửa sổ Qt ngoại tuyến trong `before/` và `after/`, báo cáo `REPORT.md`, chỉ mục `manifest.json` và `SHA256SUMS`. Tại thư mục này, dùng `sha256sum -c SHA256SUMS --quiet` để kiểm tra. Ảnh có dạng `fk44-3d-1366x768-090.png`. Bốn mốc 000, 090, 342 và 385 lần lượt là đầu cảnh, tâm xe gần hộp nhất trong các mẫu, lần đầu trong vòng 5 cm và kết quả cuối.

## Giới hạn quyền

`demo/overview.config` là cấu hình GUI dự thảo tách rời, chỉ đổi cửa sổ và camera của observer, giữ các kênh đọc cảnh. Tâm ngắm tại gốc, vị trí (−6, 0, 16) m. Lớp phủ bản ghi nằm trong Qt. R6 dùng cấu hình riêng cho Gazebo. Chưa kiểm chứng camera trực tiếp. Không thay `observer.config`, không nối cấu hình này vào launcher hay guard. Muốn xem trực tiếp cần quyền SIM riêng cho trình diễn, kiểm camera, cô lập, hash, observer, lệnh và guard một lượt theo ACR §21.2, §21.3, §23.3. `scripts/demo_3d.sh` thuộc đường chạy cũ có kiểm quyền. Hai lệnh trong bảng phát lại hoạt động độc lập với quyền SIM.

Kiểm thử giao diện ngoại tuyến từ gốc dự án.

```bash
QT_QPA_PLATFORM=offscreen OPENBLAS_NUM_THREADS=1 python3 -B -m unittest demo.test_demo demo.test_session demo.test_cad demo.test_fullmap
```
