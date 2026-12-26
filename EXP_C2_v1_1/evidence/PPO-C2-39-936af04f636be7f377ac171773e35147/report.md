# PPO-C2-39 · B-Hybrid · 25/12/2026

**SUPPORTED_IN_THIS_SAMPLE**. Trên 80 cặp đã khóa, B-Hybrid đạt 80 goal với giữ hợp lệ. B lịch sử kết thúc cả 80 lượt bằng STUCK. Hai bên vào vùng cùng tick ở cả 80 cặp. Lợi ích quan sát được thuộc bộ chọn yêu cầu zero kết hợp B trên proxy này. Không có bằng chứng PPO tự học dừng.

## Mode, phạm vi và danh tính

OFFLINE_IMPLEMENTATION và đánh giá nghiên cứu Python 2D duy nhất. Worker online, lane PPO, bridge xác nhận running đúng PID 98727 và log job. Đối chiếu SHA-256 JSON UTF-8 gọn [lane,request,brief] với inspect_job và cơ sở dữ liệu chỉ đọc. Không gọi approve hay submit.

- Request `PPO-C2-39-20261225-BHYBRID-01`, job `936af04f636be7f377ac171773e35147`, SHA-256 `63eb3a67e1990c4502f031e94d9095ae3c6ef6f0dc5ecc973fff938aed4aed50`.
- C38 `f20719f560e2b0ae6dba57eb5372c82d`, SHA-256 `97b4e69779490b4d88063057047edcdcfb82000edb984766425a8453190dad5f`.
- Worktree `/home/hazan/codex-lanes/PPO` trước và sau sạch, HEAD tách `e9e1cc0244e0026d36d6957ee98b175b567da573`, tree `7d57d30f04de0df205b4934d970f1679a0ece19e`. git --no-optional-locks status --short --branch, rev-parse HEAD HEAD^{tree}, diff --check và diff --cached --check không báo thay đổi hay lỗi. Không stage, commit, push hoặc đổi nhánh.

## Nguồn đọc và kiểm tra bất biến

Đã tham chiếu Architecture DOCX, AGENTS, plan, registry, ledger đến B2.2 closure, Observation V3, ACR Roadmap B, C38 method, bounds.py, design, audit, dữ liệu và các tệp ghim C37/C36/R2/R1/C34. Authority chính vẫn là Architecture, C38 chỉ quy định nghiên cứu được duyệt. Đã dùng pins.py, sha256sum -c, parser ngoại tuyến, đối chiếu digest trước cohort, sau cohort, sau khóa và sau audit. after.log ghi kết quả sau audit.

| Mục | Số khớp hoặc SHA-256 |
|---|---|
| C38 inputs.json | 178/178 · 7d4b5451d3fbb47bd505b5bd665ac3c086799f3e534f37ae1c465978a1ed0162 |
| C38 manifest | 9/9 · dae10c40a2e3c91f68185335fe18fd1bd39bad91f8fcf21db4697228f0cd9454 |
| design.md | a3a619ae8c1fe665781500d83ac65d9f850267d92c0630f0bc17b744e75d6083 |
| bounds.csv | 48f6f88320a40c2e7c42fc64871bf09f15005c1141e4a9e1419245b7904fdab7 |
| audit.md C38 | 9f55f7239b9ce499bc405654e060c765e75768f8efcaa9257af2cde3373b17a0 |
| C37, C36, C35-R2 | 11/11, 19/19, 32/32 |
| test.lock, run.lock R2 | 8/8 mỗi tệp · 38a7955f20bafe393fec3d2ac4c2431f5f1b87b59e83b85aec47f72839781bcf |
| C18-R1, C24-R1, C26, C28, C30, C32, C34 | 73 + 40 + 33 + 28 + 32 + 19 + 40 = 265 mục theo verify gốc |
| R1 round1/proxy.py | dd0159c370baded626fc475e3994d80ad52375f230521eac726c104e165de68b |
| B.zip C34 | 4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6 |
| Fingerprint tensor trước và sau | 1a22b370c3d3ef92318b83edfdbf7b28e2cae205ab9135ba6b50c69e0fc58e8a |

## Tệp mới và phương pháp

Gốc `/home/hazan/ppo_experiments/EXP_C2_v1_1/`. Chỉ tạo hai thư mục dưới đây.

- `PPO_C2_39_936af04f636be7f377ac171773e35147/` gồm method.md, plan.json, pins.py, meter.py, candidate.py, once.sh, assess.py.
- `evidence/PPO-C2-39-936af04f636be7f377ac171773e35147/` gồm khóa, log, cache cục bộ, kết quả, audit riêng và báo cáo này. pairs.csv có từng cặp và cột fail, detail.csv bổ sung thời điểm và biên dư. episodes.jsonl giữ bản ghi R2 mở rộng. trace.gz và extra.gz đọc theo method.md. events.jsonl, preflight.json, finish.json, once.log và meter.jsonl ghi lịch thực thi. usage_freeze.jsonl là phần đã khóa của usage.jsonl. manifest.sha256 liệt kê đúng 24 tệp. audit.sha256 tách riêng.

Môi trường R2 Python 3.12.3, NumPy 1.26.4, Torch 2.7.1+cpu và SB3 2.7.0. Một lần bash once.sh, một lần python3 -B assess.py. Không đổi R1, reset, geometry, nhiễu, Observation81, reward, tiêu chí terminal, action decoder, checkpoint hay limiter. Tính B deterministic với vy, chốt ở lần đầu 10 × float64(x[72]) ≤0,10 m. Chọn ba +0 ngay quyết định đó trước limiter. Kiểm hiệu lực mỗi bước, lỗi thì dừng không tạo transition. Chốt riêng mỗi lượt, không dùng GT, bảng C37 hay nhãn tương lai để chọn lệnh. Chỉ ghi GT để đo. Không có nguồn lệnh ROS. Proxy không triển khai watchdog/veto ROS. Thời gian mô phỏng cố định theo tick.

Đủ 80 reset và cặp theo thứ tự R2, 16 key, 5 cảnh, seed 3516. Đã so đúng 9.828 quyết định trước kích hoạt đủ 21 trường, cả 80 quyết định kích hoạt khớp input/obs, tail, mean/raw, clip, target và std. R2 lưu digest 81 float32, C37 xác thực 9 float32 cuối. Băm lại 324 byte mới và so digest lịch sử. Không có byte gốc toàn bộ để băm lại. Sai khác cho phép chỉ bắt đầu tại chọn candidate. Đã kiểm tra tĩnh, fixture thuần trong candidate và đối soát độc lập từ log.

## Tiêu chí và guard

| Chỉ số | B lịch sử | B-Hybrid | Kết quả |
|---|---:|---:|---|
| Goal và giữ 101 mẫu | 0/80 | 80/80 | Đạt |
| Zone | 80/80 | 80/80 | Đạt |
| Clean zone có hộp | 64/64 | 64/64 | Đạt |
| Ô R2 | 4/4 | 4/4 | Đạt |
| Collision / OOB / quay lại | 0/0/0 | 0/0/0 | Đạt |
| Hở toàn đường ≥100 mm | 80/80 | 80/80 | Đạt |
| Min toàn đường, m | 0,17913479459036147 | 0,17913479459036147 | Đạt |
| STUCK / cutoff | 80/0 | 0/0 | Mô tả |
| Action / tick | 18.016 / 180.160 | 10.836 / 108.360 | Chỉ cột mới tiêu quota |
| Thời gian trung bình, s | 22,520 | 13,545 | Khác thời điểm kết thúc |
| Quãng đường trung bình, m | 2,888371 | 2,019173 | Khác thời điểm kết thúc |
| Tổng biến thiên yaw trung bình theo action, rad | 3,087510 | 1,153286 | Mô tả |

Top là đúng 32 ID trong plan.json, mỗi key có C1_top và top. 32/32 không đổi. 32 bottom không đổi. 16 empty tăng, tăng lớn nhất 22,957 mm. Danh sách giảm mọi nhóm rỗng. Min chung tại B_v35_o4_C1_top. Min sau trigger 539,203 mm, không vi phạm. Giữ hợp lệ khi d thật ≤0,15 m, tốc độ issued XY ≤0,03 m/s và |wz| ≤0,05 rad/s, không contact hay lỗi. Từng ô đều đạt 8/8 empty, 8/8 top, 8/8 bottom, cả hai cùng key 8/8 so yêu cầu ≥6/8 và 0/24 collision/OOB. Min iC1, ieasy, oC1, oeasy lần lượt 201,645458 / 289,849123 / 179,134795 / 274,715757 mm. Empty dùng chung, đếm một lần khi tổng hợp.

| Điểm cần lưu ý | Kết quả |
|---|---|
| Yêu cầu zero và chuyển động | 80/80 vẫn có issued khác zero ở tick đầu phanh. Tới issued zero sau 24–34 tick. Không contact nên v thực trong proxy trùng issued. Measured vẫn có nhiễu. |
| Giữ và thời hạn | 101–107 mẫu liên tiếp, 11 lượt đúng 101. Từ trigger đến mẫu giữ đủ 1,18–1,29 s, đến commit 1,20–1,30 s. Không lượt nào quá 1,40 s. |
| Cận C38 tức thời | 80/80 trong cận riêng từng cặp. Quãng đường sau trigger 7,740–24,296 mm, cận lớn nhất 26,710 mm. Biên dư quãng nhỏ nhất 0,006992 mm. Không chạy biến thể trễ. |
| Nhiễu sau kích hoạt | Không quan sát lần vượt lại 0,10 m. Nhánh giữ khi vượt lại được kiểm tra bằng fixture thuần. |
| Tương đương | Không thấy lệch tiền tố hoặc điểm kích hoạt. Đối soát tọa độ float có sai khác hình học ≤4,45×10⁻¹⁶ m, không dùng dung sai chấm guard. |

## Tài nguyên, audit và giới hạn

| Mục | Quan sát |
|---|---|
| BOOTTIME từ Worker | Bắt đầu cohort 399,653 s, kết thúc 581,107 s. Thời gian cohort 181,455 s, 59,72 action/s. Dự phóng lớn nhất tới giây 1.077,15. |
| Chi phí ghi | Append 0,0534 s và tạo/ghi bảng phụ 1,6385 s, tổng khoảng 0,93% thời gian cohort. Không gồm toàn bộ wrapper, flush hoặc tải máy. extra.gz 7.797.942 byte. |
| CPU và bộ nhớ | CPU 12, 1 luồng tính. RSS cây lớn nhất lấy mẫu đến audit 1.199,16/1.500 MiB. Không biết đỉnh giữa mẫu. |
| Lưu trữ | Ban đầu 2.424 MiB khả dụng. Giữ trên 1.088 MiB và 10.000 inode tại các mốc. Không ghi đè hay xóa log. Số chốt trong closing.json, gồm dự phòng cho chính tệp chốt. |
| Khoảng giám sát | Mẫu rời đầu kỳ, định kỳ từ giây 134,314 theo log, không phải 137 như ước lượng trong method.md. Xấp xỉ 3 s mỗi mẫu và mọi cuối episode. Không có giám sát syscall toàn máy, không khẳng định biết mọi đỉnh hoặc byte tạm đã giải phóng. |
| Lượt bổ sung | Không pilot, chạy B lại, chạy bù, chọn mẫu, đổi ngưỡng hay sửa sau triển khai. Một audit bằng mã tính độc lập cùng tác giả, không duyệt bởi người thứ hai. |

- SHA-256 before.sha256 `820afe79dbf8a7cd86f68f500d0cb15192c4a5b53535e491fe1a0cc12aa4f2ae`.
- SHA-256 manifest.sha256 `5211de3cc5641f9acccecc2c011a7e3b559f326002f7ca10f17c62a1c90fd5db`.
- SHA-256 audit.md `1355f9492d4f3cc108ff85a94b1e631395ee8460b4d864f53462ca39ba3fb034`.
- SHA-256 audit.sha256 `f458a198854c7a7c418ba1c825321b469993b7cdf55e0e2a98f9e413f70cd33d`.

Audit xác nhận kết luận và các giới hạn. Không thấy ghi ngoài phạm vi khi đối chiếu Git, các tệp ghim và danh sách thư mục gốc. Không sửa Architecture, AGENTS, governance, dữ liệu lịch sử hay lane khác. Không build ROS, training, optimizer, Gazebo, HIL, robot thật hoặc final_test. R1 chỉ được chấp thuận một phần. Hai sai lệch phân loại LiDAR 8 m, tiny-yaw, T11 NOT_RUN và C2-35 geometry, C2-35-R1 INCONCLUSIVE được giữ nguyên. Mẫu đã dùng thiết kế và các cảnh cùng key dùng chung nhiễu. Không suy rộng, không kết luận phanh vật lý, DWB, waypoint trung gian, TTL, jerk, watchdog, receipt hoặc thay đổi POLICY.

## PLAN_UPDATE_PROPOSAL

PPO-C2-39, không branch mới, HEAD tách và base e9e1cc0244e0026d36d6957ee98b175b567da573, không commit mới. IMPLEMENTED_OFFLINE_ONLY, RUNTIME_NOT_APPROVED, PRODUCTION_RUNTIME_NOT_APPROVED. Đã đối chiếu C38, C37, C36, R2 và B, bảo lưu giới hạn R1. Chưa có bằng chứng ngoài mẫu và production. Đề nghị Owner xem xét ghi nhận riêng kết quả nghiên cứu trong mẫu. Không đổi plan, ledger hoặc tự cấp nhiệm vụ tiếp.
