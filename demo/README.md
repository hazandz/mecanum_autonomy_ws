# Phát lại FINAL48 trên B23

Từ thư mục gốc của worktree PF03-R5 trên máy chứa bản ghi, chọn một lệnh.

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

`demo/overview.config` là cấu hình GUI dự thảo tách rời, chỉ đổi cửa sổ và camera của observer, giữ các kênh đọc cảnh. Tâm ngắm tại gốc, vị trí (−6, 0, 16) m. Lớp phủ bản ghi nằm trong Qt. Chưa nối lớp phủ vào Gazebo trực tiếp, chưa kiểm chứng camera bằng Gazebo. Không thay `observer.config`, không nối cấu hình này vào launcher hay guard. Muốn xem trực tiếp cần quyền SIM riêng cho trình diễn, kiểm camera, cô lập, hash, observer, lệnh và guard một lượt theo ACR §21.2, §21.3, §23.3. `scripts/demo_3d.sh` thuộc đường chạy cũ có kiểm quyền. Chỉ hai lệnh ở đầu tài liệu dùng cho phát lại.

Kiểm thử giao diện ngoại tuyến từ gốc dự án.

```bash
QT_QPA_PLATFORM=offscreen OPENBLAS_NUM_THREADS=1 python3 -B -m unittest demo.test_demo demo.test_session demo.test_cad demo.test_fullmap
```
