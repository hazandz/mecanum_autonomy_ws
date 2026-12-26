# PPO-C2-01 · EXP_C2 v1.1 · Bản bàn giao trước audit, 20/12/2026 (+07)

## Phạm vi và quyết định
OFFLINE_IMPLEMENTATION, chỉ Python 2D. Bridge inspect trả running, lane PPO, 799cfbda1495696b21d019b81b933e17, request PPO-C2-01-20261220-e9e1cc02-01, SHA-256 409fc0af9a4bd7b16c3f3a04317eea43d00975f130c3e199fb916b51385108c2. Căn cứ trực tiếp là lệnh đã duyệt do bridge giao và quyết định Owner 20/12 trong lệnh. Không có biên nhận chữ ký Owner riêng trong kết quả inspect. Mẫu thời gian đầu 18:39:50 +07, monotonic 1622.506208026 s, không phải dấu khởi chạy phía máy chủ. Giới hạn nội bộ ngừng lệnh trước 8200 s monotonic, tiến trình kiểm tối đa 40 hoặc 90 s. Không sử dụng timeout bảy ngày.

B = e9e1cc0244e0026d36d6957ee98b175b567da573, tree 7d57d30f04de0df205b4934d970f1679a0ece19e. I = 3fbfb42acd79d0ab1a14f407b61734027e3b8077, tree 10cb8ffba44fe81c9a1b8040008a77ff4b03660a. Git chỉ đọc ở /home/hazan/codex-lanes/PPO. Origin https://github.com/hazandz/mecanum_autonomy_ws.git. Xác minh đối tượng I theo SHA do Owner chỉ định và lịch sử commit. Không có ref cục bộ origin/integration/implementation, không suy ra HEAD từ xa. B và I có chung DOCX a7b5878bc4d8d2213dd72cf5ec35ada508166902, AGENTS 4316ca2d9f298e4f260a1551d902bf78316041d4 và 4 blob toán học.
- actions/ppo_decoder.py 122d37fed75693de067c1e4b6d475440708ce1cb
- observations/local_training_reference.py 2f1049a2bdc0574df1e6d2a0940f367b5a4a6aac
- rewards/manager.py 47b71bcb991a84460c0f7f4d4647bb9dc0b01f54
- termination/manager.py 84f63da353eb650f0b91af5ea382e759d39e9085

DOCX §§19–20, 38 và điều kiện cuối chỉ cho train/evaluate sau Gate 1. AGENTS §§2, 7.2, 8 và governance. PEP-001 I 0.10.18, B 0.10.17, Metadata, Authority and scope, Mandatory Git workflow, hàng WP-10 phụ thuộc 04/06/08/09 và Plan change control L131–140. Registry chỉ định ACR Roadmap B. Ledger B2.2 CLOSED_INTEGRATED không cấp quyền tiếp theo. ACR I bfdfa0a163cc00a2dd8b35c3435b242718a88be8, B 9c41bafb8677182d18cd431e56124d86420125ad. §§2–4 giống nhau, §2.2–4 giới hạn Gate, Gym trước update và bootstrap, §3.1–9 quy định receipt, đo, reward, terminal và commit, §4 phân ranh B1/B2/B3. §19 riêng I giới hạn B2.3. Không dùng §19 cấp quyền proxy. Diễn giải ngoại lệ L2 một lần từ Owner chỉ cho fixture độc lập, không chuyển trạng thái, thay phụ thuộc, sửa contract hay giao Git nên không kích hoạt thủ tục sửa PEP/ACR. WP-10 vẫn BLOCKED_BY_DEPENDENCY. Không thay bàn giao canonical bằng bản này.

## Phương pháp và bằng chứng

R=/home/hazan/ppo_experiments/EXP_C2_v1_1, S=PPO_C2_01_799cfbda, E=evidence/PPO-C2-01-799cfbda1495696b21d019b81b933e17. Đường dẫn trong manifest tương đối R. Kiểm pwd -P, git --no-optional-locks status --short --branch, git rev-parse HEAD, git ls-tree, git show, git diff -U0, git diff --check, DOCX XML trong bộ nhớ, namei -l, realpath -e, df -h, free -h, find, sha256sum --check --quiet evidence.sha256 wheels.sha256, timeout -k 2 40 .venv/bin/python -IB "$S/check.py". R ngoài Git 0700, chỉ lib64 trỏ lib trong venv, 19 GiB đĩa trống, 8.4 GiB RAM khả dụng lúc kiểm. before.log lặp lại sau khi tạo thư mục riêng, after.log sau test. Ba SHA-256 và digest gộp đường dẫn/nội dung PRE-02 khớp trước/sau. Kiểm 38 phiên bản theo lock. Hai lỗi tra cứu dự kiến là thiếu remote ref cục bộ và R ngoài Git. Tra cứu bridge inspect lỗi khởi tạo MCP lần đầu rồi đọc được. Lần in before.log sau cd báo sai đường dẫn, kiểm tra lại đúng tệp từ R, nội dung kiểm có exit=0.

Lệnh mỗi lần từ R, umask 077, ATTEMPT tương ứng 01–04, HOME=XDG_CONFIG_HOME=R/E/home, TMPDIR=R/E/tmp, XDG_CACHE_HOME=R/E/cache, MPLCONFIGDIR=R/E/cache/mpl, MPLBACKEND=Agg, PYTHONDONTWRITEBYTECODE=PYTEST_DISABLE_PLUGIN_AUTOLOAD=OMP_NUM_THREADS=OPENBLAS_NUM_THREADS=MKL_NUM_THREADS=1. timeout -k 3 90 .venv/bin/python -IB "$S/run.py". Mỗi log có hash đầu vào, pytest -s -vv không cache, mã thoát. 01 T01–10 exit 0 khi chưa thêm T11. 02 T01–11 exit 0, ngoại lệ atexit dọn tạm do guard xử lý sai dir_fd, lưu nguyên log và tệp tạm PyTorch. 03 exit 0 sau sửa và thêm horizon đủ bước. 04 exit 0 sau tách tham số quan sát và thêm kiểm. Không skip trong 04. Không dùng lại probe. T11 sau cập nhật NOT_RUN. Guard chỉ giám sát sự kiện Python, không phải trace mọi syscall.

## Đối chiếu theo dòng attempt-04.log

| Ca | Dòng | Đầu vào, chuẩn và kết quả |
|---|---|---|
| T01 | 17–21 | Bốn lịch sử vận tốc, collision, goal, stuck. Reset origin seed 42 trùng byte mẫu sạch, epoch +1, zero, baseline 2 m. |
| T02 | 22–26 | Trái, yaw π/2, trùng đích và vượt 10 m. [0.1,1,0], [0.1,0,1], [0,0,1], [1,0,-1] trong 1e-6. |
| T03 | 27–42 | Oracle giao 4 cạnh và khoảng góc dùng độ, 5 tia/sector. 0,1,35,36,71 và 4 m, so toàn vector 1e-12. Lỗi scan hủy step. |
| T04 | 43–68 | Tích phân giải tích từ nghỉ 0.0025 m và 0.05 m/s. +vy tại yaw π/2 ra −x. Tổ hợp so h/2 sai tối đa 3.90e-11. Bác dtype/shape/miền/nonfinite. |
| T05 | 69–75, T11 | Thay oracle, khóa scan, giữ kênh đo và lệnh. Trùng byte kể cả khi reward đổi. Actor và critic trùng, tick cũ/tương lai và epoch sai bị bác. |
| T06 | 76–91 | Đối chiếu năm khoản từng bước, 0.04, −0.06, −0.01. Phản ví dụ bên dưới. |
| T07 | 92–110 | Mốc 0, 90 tick chưa đủ, 100 đủ. Mất giữ tick 50 do xa, nhanh và quay, vào lại 51. Đường kính 0.10 trượt, thiếu lịch sử trượt. Chạm x=3.77 tick con 7, issued 0.035, v vật lý 0. Ưu tiên đồng thời kiểm bằng fixture cờ. |
| T08 | 111–128 | DummyVecEnv giữ terminal_observation không alias. Chuỗi ±vx cố định 100 bước mỗi chiều, 6 chu kỳ. 1024 và 1199 chưa done, 1200 chỉ truncated. Mock V cuối 2, Vreset 100, r=1, true terminal 1, timeout và cutoff 2.99, loại 4.98 và 100.5. Stage chỉ mock sau đoạn 10. |
| T09 | 129–150 | Hai traceback chủ ý. Lỗi giữa đoạn và lỗi on_rollout_end sau GAE đều raise, commit và update giả không gọi. Sáu gói sai bị bác trước tổng hợp. |
| T10 | 151–156 | Oracle ngoài proxy bắt riêng từng biến thể dấu vy, requested, sector, phạt, bootstrap. |
| T11 | 157–198 | Gymnasium và DummyVecEnv thật, tái lập seed, thứ tự hook chỉ mock T08–09. Cấu hình resolved trong log. Inference CPU không gradient. Sai số logp Gaussian 4.77e-7. Dấu vân tay state_dict trước/sau và nạp lại trùng, Adam rỗng, không thu mẫu để học, 0 cập nhật. |

T06 tại (3.76,0), yaw 0, goal (2,0), v, đo và issued cũ (0,0.1,0), u_prev (0,0.5,0). Cấy trạng thái fixture sau reset. Với action (b,0.5,0), bước j có x=3.76+0.0025 b j², y=0.01j, clearance=0.01−0.0025 b j², smooth=−0.002 b cho b=0 hoặc 1 tới chạm. Chiết khấu 0.995 từ số mũ 0. b=0 trong 100 bước chưa kết thúc −16.415884047433618, b=1 hai bước collision −15.363090135265844. Sai số so công thức độc lập ≤7.11e−15. Chênh +1.052793912167774 nghiêng về chạm trong so sánh hữu hạn này. Chưa biết phần tiếp theo của nhánh song song. Không chỉnh reward.

## Giới hạn
Chỉ đĩa phòng trống, reset biết pose, trục SI, 10 ms, giữ đích theo mẫu kể cả reset, cảm biến tổng hợp. Mốc biên hướng ra xử lý sai số cộng dồn tối đa 4 ULP. Chốt lệnh giới hạn của khoảng va chạm, dừng ở phần đoạn đã đi, ghi sự kiện ở tick cuối khoảng. Cửa sổ stuck dùng 101 mẫu không đứt. Sự kiện chẩn đoán riêng, hạ tốc cách mốc giữ 0/100 tick so với 101, vận tốc 0.02 m/s vẫn đạt. Tỷ lệ ngang 1 cả hai chiều nhưng tích phân hướng ±0.0025 m, góc giữa đoạn, bỏ góc khi d=0, NA nếu đứng yên. Không chứng minh dùng ngang hiệu quả hoặc học phanh. Không có chuyển động động cơ, trượt, ACK, Safety, Q32, ROS, Gazebo, runtime, train/dev/eval, HIL, hardware, Gate hay thay đổi Git.

PLAN_UPDATE_PROPOSAL · PPO-C2-01, không branch/commit, tham chiếu B và I ở trên. PRE-02 và ngoại lệ một lần đủ cho proxy. IMPLEMENTED_OFFLINE_ONLY, RUNTIME_NOT_APPROVED. Chờ audit bản đóng băng và Owner xem T06. Không đề nghị đổi PEP, Ledger hay trạng thái chính thức. Kết quả audit độc lập báo riêng sau freeze.
