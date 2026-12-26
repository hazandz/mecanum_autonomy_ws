# PPO-C2-02 · EXPERIMENTAL_ONLY · STOPPED_P1

Ngày 20/12/2026, giờ Việt Nam. PID 26467 của bridge bắt đầu lúc 19:52:17, monotonic xấp xỉ 5969 s. Giới hạn 7200 s, mốc chặn bảo thủ 13160 s. Job ed9f337fb99499383e4eb547e3b25661, lane PPO, request PPO-C2-02-20261220-116860fc-02. Lệnh trực tiếp xác nhận đã duyệt. inspect_job, bridge_status và bản ghi chỉ đọc của job khớp PID, trạng thái running và SHA-256 tính từ JSON UTF-8 gọn [lane,request_id,brief] trong authority.json. Bridge không trả biên nhận riêng ghi danh tính người duyệt. Không gọi approve_job hoặc tạo job khác.

Căn cứ phân loại EXP_C2 của Owner chỉ áp dụng nghiên cứu Python 2D độc lập. Đọc Git ở B và I theo prompt, Architecture DOCX trong bộ nhớ, AGENTS, PEP, Registry, Ledger và ACR §§2–4. Không thay đổi Gate hay tiến độ. Đường dẫn tương đối theo /home/hazan/ppo_experiments/EXP_C2_v1_1. D là PPO_C2_02_ed9f337fb99499383e4eb547e3b25661. O là evidence/PPO-C2-02-ed9f337fb99499383e4eb547e3b25661.

P0 đạt các mốc Git và đầu vào ghi trong before.log. Đã đối chiếu importlib.metadata, find_spec, lock, quyền, realpath, dung lượng và RAM trước ghi. Cả 6 bản sao trong D khớp cmp với round2. Tệp verify.sh trong D, chạy bash verify.sh trước và sau lần kiểm thử, exit 0 và cmp before.log after.log exit 0. Hai bản gồm hash tổng hợp nội dung tệp thường trong .venv.

Lệnh kiểm thử duy nhất từ D, với P là .venv/bin/python tuyệt đối và left là số giây nguyên còn lại đến 13160.

```bash
timeout -k 3 "$left" env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME=$O/home TMPDIR=$O/tmp XDG_CACHE_HOME=$O/cache MPLCONFIGDIR=$O/cache/mpl OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=11 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ATTEMPT=fixture O=$O D=$D "$P" -B -s -m pytest -p no:cacheprovider -svx test_proxy.py test_r1.py > "$O/r1-tests.log" 2>&1
```

Exit 1, 30 đạt, 1 lỗi, 9 chưa chạy trong 40 ca. Tôi đã đặt bản sao test_r1.py thẳng trong D và thiếu tệp ở cấp cha. Dòng 219 dùng parents[1]/t06.json, vì vậy tìm tại R/t06.json. Bản R1 gốc có tệp ở cha round2 với SHA-256 84b63b04e5e70c12535c1d250bc1e7691c04eb939924ae4f52050cc24fbfd65f. Đây là lỗi bố trí bản sao, chưa kiểm tra được năm nhánh T06 trong lần này. Không sửa, không thử lại. probe-fixture.zip là fixture T11 trước học của R1. Không tạo trainer, không bắt đầu seed học 11, không cập nhật optimizer, không đánh giá. Ngân sách pilot đã dùng 0 bước train, 0 bước eval, 0 update. Không có kết quả hành vi hay hiệu năng pilot. Không thể xác nhận T11 sau học, bootstrap thật của pilot, đối chứng hay tính lại quỹ đạo pilot. Không chuyển artifact vào hệ thống chính thức.
