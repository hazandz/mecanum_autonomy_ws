# PPO-C2-42 · Phân tích khoảng hở G4 · 25/12/2026

**PARTIAL_FINDINGS** về nguyên nhân. **PRE_TRIGGER_VIOLATION_CONFIRMED** cho cả năm cặp top. Kiểm toán **PASS_PROCESS_ONLY**. C41 vẫn là LIMITATIONS_FOUND_IN_THIS_STRESS_SAMPLE. PRODUCTION_RUNTIME_NOT_APPROVED.

## Phạm vi, định danh và thẩm quyền

AUDIT_STATIC, phân tích ngoại tuyến trên chứng cứ đã khóa. Chỉ ghi hồ sơ C42 tại /home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-42-f48a7ec0b39c2c0c624cda32aa7426ea. Trạng thái bridge running đúng job PPO-C2-42-20261225-G4-CLEARANCE-01, id f48a7ec0b39c2c0c624cda32aa7426ea, SHA-256 be018b710129d04db5cfe2f82edc01944a0a8801f9340f573938291698433b55. PID Codex 115437, cha bridge 98480, đối chiếu phiên, cwd, fd nhật ký, thời điểm khởi động, hàng job và băm theo bridge.py. Không tự phê duyệt. Không chứng thực độc lập danh tính người bấm duyệt.

Lane PPO tại /home/hazan/codex-lanes/PPO, HEAD tách e9e1cc0244e0026d36d6957ee98b175b567da573, tree 7d57d30f04de0df205b4934d970f1679a0ece19e. Đọc DOCX Architecture, AGENTS.md, PROJECT_EXECUTION_PLAN.md, CANONICAL_SOURCE_REGISTRY.md, PROJECT_PROGRESS_LEDGER.md theo phạm vi. DOCX giữ thẩm quyền, không nâng proxy nghiên cứu lên đường điều khiển chính thức. Đọc định nghĩa tĩnh C18-R1 round1/geometry.py segment, metrics.py classify, proxy.py sectors, reference, assemble, decode và giới hạn, C41 protocol.md, cohort.py, once.py, assess.py, audit.py, pins.py và dữ liệu tương ứng. Không nhập mã đó.

C41 b643acd963ee4bac53c7e81c576466f2, PPO-C2-41-20261225-ROBUSTNESS-01 đã kết thúc, SHA-256 9a034fe9d46f55f49bed902cfbe592b6f46f442e52f9cf52fd7196ec5738e6ce. Hai thư mục PPO_C2_41_b643acd963ee4bac53c7e81c576466f2 và evidence/PPO-C2-41-b643acd963ee4bac53c7e81c576466f2 dưới /home/hazan/ppo_experiments/EXP_C2_v1_1. Đối chiếu 48 mục, 43 đường dẫn riêng, và 2.366 tệp gốc, 25 danh sách 480 mục, 18 khóa 188 mục theo ánh xạ prep0 C32. So before.json, prelock.json, verified.json, after.json, final.json và closing.json. Có băm byte checkpoint, không giải nén hay nạp. Lần kiểm tra sơ bộ giới hạn sai thư mục vào EXP, dừng ở phần tài liệu PPO. Đã xác minh 16 đường dẫn thuộc đúng worktree nằm trong danh sách C41 và đưa đúng hai gốc vào kiểm tra trước phân tích. Không có băm lệch.

| Đầu vào C41 | Số khớp | SHA-256 |
|---|---|---|
| before.sha256 | 15/15 | 6e623fdb55159682e7a76cc58545fa1bb6bc62a5ddd6d3b018bbe97e45bae09f |
| manifest.sha256 | 16/16 | bd612ca4f775ce766d2ea25f32bb21895c0fcd1880ab957a80c9857e04b3ed5e |
| audit.sha256 | 4/4 | 52ad5c3ec2ce06351fde644d8d93b4d5bd2353ef3bf1209bf833de092c61d1da |
| delivery.sha256 | 13/13 | 5041a663ed561b17ceb6325a74a4915a06307f37eaf0d3a217ab872e60c868cd |
| report.md | 1/1 | 40becb2284f4529939f8aeb179d5243d10272272549bb1a3b4bc5c3c1c5127c9 |
| plan.json | 1/1 | be664fbf55fba486629a94ce78d0ced96e772aa340ff021a3409e6956986f7a4 |
| bảng băm đầu vào | 2366/2366 | e2efa3a9d6fa87b53ca1f18dc87b892c881ece39d64247b71ae73e21b751343b |

## Kiểm tra và giới hạn

Dùng git --no-optional-locks status --short --branch, git rev-parse HEAD HEAD^{tree}, git diff --check và git diff --cached --check, diff --quiet hai phía, sha256sum -c, parser DOCX và JSON. Git sạch trước và sau. Không sửa repo, tài liệu, thuật toán, cấu hình, dữ liệu cũ. Không build, test sản phẩm, stage, commit, push, tạo job, thay ngưỡng, tái chạy, tái dựng tín hiệu, lập đường mới hoặc kiểm tra vật lý. Không nạp mô hình, suy luận, huấn luyện, gọi môi trường, chạy ROS, Gazebo, Nav2, HIL hoặc robot. Lượt, hành động và tick mới đều bằng 0.

Các lệnh chính chạy tại thư mục C42 với E, S trỏ đến chứng cứ, nguồn C41 và X, J, K là gốc EXP, id C42, id C41. Không chạy lại kiểm toán.

    taskset -c 12 python3 -B integrity.py pre
    sha256sum --check method.sha256
    taskset -c 12 python3 -B extract.py
    taskset -c 12 python3 -B display.py
    taskset -c 12 python3 -B tables.py
    taskset -c 12 python3 -B integrity.py lock
    sha256sum --quiet -c freeze.sha256
    taskset -c 12 python3 -IB independent.py
    taskset -c 12 python3 -B integrity.py post

Sai lệch lớn nhất của extract.py với nhật ký là 3,33×10⁻¹⁶ m cho khe, 2,22×10⁻¹⁶ m cho d. Kiểm toán đúng một lần tại PID 115980, cùng tác giả và phiên, tiến trình Python riêng sau khóa 17 tệp. independent.py tính từ đầu với cực tiểu hàm lồi bằng chia ba và khoảng cách giữa các hộp suy biến bằng Decimal cho chứng nhận. Đọc lại đủ 148.090 đoạn, sai lệch lớn nhất 4,44×10⁻¹⁶ m. Đối chiếu bảng JSON, 60 cửa sổ, đầu vào, điều kiện áp dụng, thứ tự, cổng tài nguyên theo mẫu. PASS_PROCESS_ONLY cho các kiểm tra đã mã hóa. Kiểm tra phân loại văn bản giới hạn ở đối chiếu số, ranh giới và nhãn, không phải thẩm định ngữ nghĩa độc lập từng câu hay từng ô Markdown. Không có đánh giá viên ngoài. Không sửa phân tích sau kiểm toán. pre.json, lock.json, post.json có cùng verified.

- freeze.sha256 d7bb04b7f8ab8ad257a62cc799cf30a80ff44dc314e6bb23f84b1e06063673a9
- audit.sha256 91f6c00547305a652044b29b23a65fe343cf4b33d2955a37a3812dd7754ca289
- audit_result.json e42d0bb585c288ecf3eefccc8422b9571a91a5b6fca04c0e44115c1355c58e24

Theo hồ sơ C41, nguồn gốc chỉ trong kiểm kê, kiểm toán chỉ độc lập tiến trình. R1 chấp nhận một phần, hai sai khác phân loại LiDAR thô ở 8 m, cảnh báo yaw rất nhỏ, T11 NOT_RUN. C35 dừng tại hình học, C35-R1 INCONCLUSIVE, C37 đuôi chín trường so với băm đầy đủ R2, C39 cùng phiên. C40 và C40-R2 tổng thể INCONCLUSIVE, riêng kiểm toán chỉ số C40-R2 PASS, nguồn gốc UNVERIFIABLE, PASS_PROCESS_ONLY, còn giới hạn giám sát. Không mở lại các kết luận lịch sử.

## Ngân sách và hồ sơ

Một luồng tính CPU 12 cho phân tích và kiểm toán, tiến trình giám sát riêng, luồng hạ tầng Codex ngoài phép tính. Ban đầu df 3458 MiB, 5.644.311 inode trống, bộ nhớ khả dụng 9.010.528 KiB. Đo định kỳ từ khoảng giây 55 mỗi 3 s, đầu và cuối chỉ có kiểm tra rời rạc. Tại giây 540 đã có 162 mẫu, RSS cây cao nhất 933.670.912 byte. Xem closing.json cho số chốt, gồm tổng bảo thủ đếm trùng write_bytes PID gốc, kích thước lớn hơn giữa biểu kiến và cấp phát, dự phòng 1 MiB cho ghi nhỏ, sửa tệp kiểm tra ban đầu và phần đóng gói cuối. Giới hạn 1200 s, 12 MiB, RSS cây 1500 MiB, trống ít nhất 1088 MiB và 10.000 inode. Không đo chính xác đỉnh giữa mẫu, ghi của dịch vụ ngoài cây, cache hệ thống hoặc quy biến động đĩa chung cho lane. Không thu hồi dữ liệu. Chi tiết tệp C42 và SHA-256 trong freeze.sha256, audit.sha256, manifest.sha256, delivery.sha256.

## PLAN_UPDATE_PROPOSAL

PPO-C2-42, HEAD tách, base e9e1cc0244e0026d36d6957ee98b175b567da573, không branch hoặc commit mới. IMPLEMENTED_OFFLINE_ONLY cho công cụ phân tích. Đủ khóa C41, quan sát và chứng nhận, một kiểm toán tiến trình. Còn nhiễu đồng biến, chưa cô lập nguyên nhân hoặc chứng minh động học. Đề xuất Owner xem decision.md. Không sửa kế hoạch hay ledger. RUNTIME_NOT_APPROVED. PRODUCTION_RUNTIME_NOT_APPROVED.

# PPO-C2-42 · Nhận định khóa trước kiểm toán · 25/12/2026

Đề nghị PARTIAL_FINDINGS về nguyên nhân. PRE_TRIGGER_VIOLATION_CONFIRMED trong dữ liệu C41. C41 giữ LIMITATIONS_FOUND_IN_THIS_STRESS_SAMPLE. Không gán nguyên nhân duy nhất.

## Quan sát trực tiếp và đối chiếu

- plan.json cases[30:40], events.jsonl theo id, trace.gz [1,2:9,9:12,16,17], extra.gz [1:10,12:16] (chỉ số từ 0, lát cắt bỏ đầu mút phải). Cả 5 top 00,02,04,06,08 và cả 5 bottom 01,03,05,07,09 đều có B và H. 5.109 quyết định trước mốc trên 40 cặp trùng nội dung trừ id. Ở quyết định chốt, đầu vào và đầu ra ứng viên B vẫn trùng. Không có clip B trong 14.809 quyết định. Không suy chính sách từ đầu ra.
- Đối chiếu số và nhãn với pairs.json, pairs.csv, audit_pairs.jsonl, summary.json, comparison.json theo extract.py. Xem bảng tables.md và dữ liệu đầy đủ độ chính xác trong cases.json, signals.json, windows.json. Tại mọi G4, issued bắt đầu khác ở T+1. Ở top, H về zero ba trục sau 25 tick. H kết thúc ở T+120 sau khi đạt điều kiện giữ, B kết thúc STUCK. Các cửa sổ M của bottom H nằm sau chốt, không được coi là đối chứng cùng pha điều khiển. 01,03,05 bottom chỉ đạt khe cả lượt ở H, B có vi phạm muộn. 07 và 09 không vi phạm ở cả hai.
- Ví dụ 00, quyết định s=1110, obs[72:81] xấp xỉ (0,02880 / 0,24558 / 0,96938 / 0,54040 / 0,22616 / 0,14871 / 0,52830 / 0,24011 / 0,14397), μ=clip (0,52829 / 0,23132 / 0,13858), target B (0,13207 / 0,04626 / 0,11086). Tại s=1260 đích quan sát 95,71 mm, thật 93,1 mm, B vẫn đề nghị vx khoảng 0,121 m/s, H chọn zero, issued 1261 còn vx khoảng 0,1185 m/s. Tách lệnh khỏi tốc độ đo.

## Suy ra bằng số

- Lần đầu <100 mm ở 1114,1122,1135,1138,1131, sớm hơn T lần lượt 1,46 / 1,38 / 1,15 / 1,12 / 1,19 s. Min chung ở 1208,1210,1212,1212,1211 sớm hơn 0,52 / 0,50 / 0,38 / 0,38 / 0,39 s. Điểm gần nhất là góc dưới phải (xmax,ymin) hộp top. Min 00 và 02 nằm trong đoạn, không đúng cuối tick. H có 267/259/236/233/240 đoạn bị đánh dấu, không hồi phục trước kết thúc, khe cuối 78,99–85,06 mm. B thoát lần đầu ở 1328/1319/1304/1304/1318 rồi tái phạm. Việc chốt không thể gây lần vi phạm đầu hay cực tiểu đã có trước đó, và không khôi phục mốc trong phần H còn lại.
- Trên 5 top, cửa sổ A khe giảm 6,10–7,32 mm sau làm tròn, vy đã phát cuối cửa sổ dương 0,041–0,047 m/s. Ở quyết định chi phối tick cuối A, target B chiếu hướng đích khoảng +0,127…+0,139 m/s và hướng hộp +0,059…+0,071 m/s. Tại M, chiếu hướng hộp xấp xỉ −0,002…+0,004 m/s, hướng đích vẫn khoảng +0,130 m/s. Khoảng sector nhỏ nhất ở quyết định đó khoảng 0,295–0,308 m (sector 54–55), tương ứng khoảng hướng tâm trừ bán kính 65–78 mm, khác thời điểm và phép đo với khe quét. Tại L, khe tăng khoảng 2,38–2,95 mm trong 100 ms nhưng vẫn dưới 100 mm. A có 0–2 tick chạm biên vx, không chạm biên vy, wz. L không chạm biên. Ở bottom H, A có khe >250 mm và yaw đầu quyết định âm, khác top. Không dùng yaw tại biên làm yaw giữa bước.
- Chỉ 5 thất bại khe của H. 40/40 H goal kèm giữ, 40/40 B STUCK, không va chạm hay OOB, zone 40/40 mỗi nhánh. Khe nhỏ nhất G1/G2/G3 cả hai lần lượt 147,17/165,56/181,50 mm. Khe H−B tăng ở v40_o3_C1_bottom G2 (+19,47 mm) và năm bottom G4 (+94,51 đến +111,88 mm), 34 bằng nhau, không giảm. Sai số cuối tăng 40/40, trung bình +66,61 mm, riêng G4 +74,46 mm. Không coi STUCK có sai số nhỏ là thành công.
- B quay lại 05,08,09 trên 40 đã qua. H 0/35 đã qua, 5 top H chưa qua là N/A. Trên 35 cặp cùng qua, B 2/35 (05,09), H 0/35, riêng G4 2/5 và 0/5. Đây là tập chọn theo kết quả qua hộp, không ước lượng tác dụng nhân quả. protocol.md, cohort.py, plan.json clean_applicable và before.sha256 gắn qua load.json trước suy luận. G4 chỉ còn 22–40 mm dọc x đến đích tại biên qua, không đủ để tiến thêm 250 mm về đích. Không tự suy bất khả thi mọi quỹ đạo từ riêng bất đẳng thức x. Không đổi luật đồng thời giảm d, không ghi nhận advance ở G4, clean-zone N/A. G1–G3 30/30 cả hai.
- Chứng nhận route dọc-ngang-dọc của plan.json đã hiện diện trước chạy. 10/10 G4 đạt ≥100 mm theo đĩa 230 mm. Hạn chế nhất 09, cuối đoạn 3 tại đích, chênh góc hộp 252 và 234 mm. sqrt(252²+234²)−230 = 113,88951714177 mm. 113,89 mm đúng khi làm tròn, phát biểu ≥113,89 mm theo nghĩa chính xác không đạt ở 09, chỉ 9/10 đạt. Không có chứng minh bám động học hoặc an toàn điều khiển từ đường gấp khúc này.

## Xếp hạng diễn giải và giới hạn

1. Mạnh nhất là cơ chế hình học cục bộ quan sát được. Quỹ đạo chung tiến xiên về đích và thu hẹp khe tới góc trước chốt, rồi tách xa góc quá ít trước khi H dừng. Hướng tới đích lấn át tránh góc chỉ là giả thuyết hành vi. Không kết luận trọng số, ý định, lỗi reward hoặc trượt bánh.
2. Hình học và hướng tiếp cận có thể làm thay đổi biên khe. Bảng tham số cho thấy phía, x và mép hộp, y đầu, y đích, yaw, key và seed đổi cùng nhau. Cặp B/H chỉ giữ cùng điều kiện bên trong một cảnh. Ghép chẵn lẻ không cô lập phía.
3. Giới hạn tốc độ thay đổi có dấu vết ở vài tick, rõ khi đưa về zero. Không có bằng chứng clip làm mất vy hay chứng minh limiter gây cực tiểu. Biểu diễn sector, sai số tham chiếu và nhiễu là khả năng chưa tách được. Có obs81 thật nhưng không có tia thô trong hai luồng. Không tái tạo chúng hoặc suy đặc trưng nội bộ.

# Đề xuất duy nhất để Owner cân nhắc

Ưu tiên đánh giá cô lập yếu tố trước khi nghiên cứu sửa thiết kế. Nếu được duyệt riêng, đăng ký trước hai khối hình học theo cỡ G4 và bốn cấu hình mỗi khối gồm mốc, chỉ đổi phía hộp, chỉ đảo yaw đầu, chỉ tịnh tiến hộp theo x về xa đích. Giữ y đầu, y đích, kích thước, mô hình và luật như nhau trong khối. Hai luồng nhiễu ghép cố định cho từng cấu hình, kiểm tra cùng mẫu nhiễu thực tế vì seed riêng không đủ khi key đổi. Kiểm tra miền và chứng nhận trước mọi lượt, không thay ca theo kết quả. Chỉ là phương án, chưa lập tọa độ, đường, job hay quyền chạy.

So sánh từng thay đổi với mốc trên cùng khối và luồng bằng khe trước chốt, thời điểm qua 100 mm, hướng lệnh và khe toàn lượt. Nếu không có chốt, báo riêng, không gán thời điểm. Chỉ xem một yếu tố là tín hiệu để nghiên cứu thêm khi chiều chênh khe trước chốt nhất quán cả bốn đối chiếu đủ dữ liệu và có đổi trạng thái qua 100 mm cùng chiều trong cả hai khối. Đảo theo luồng hoặc không đủ dữ liệu thì chưa phân biệt được. Không ước lượng tương tác đầy đủ. Giữ các cổng C41 độc lập, gồm goal và giữ, khe ≥100 mm toàn lượt, không va chạm/OOB, không mất zone hoặc clean-zone khi áp dụng, không thêm quay lại. Đóng băng applicability trước chạy. Không đề xuất sửa từ mẫu này.

Dự trù 16 cặp B/H, tối đa 32 lượt, 9.600 quyết định, 96.000 tick, khoảng 20 phút và 48 MiB gồm kiểm toán riêng, cần thẩm định ngân sách và duyệt mới.

# PPO-C2-42 · 25/12/2026 · AUDIT_STATIC
Đầu vào pre.json, toàn bộ plan.json theo thứ tự, không lọc. Đọc trực tiếp hai luồng JSON nén song song theo once.py 135–199. Kiểm tra reset đã ghi, epoch, tick, chuỗi digest, obs81 little-endian float32, trigger đầu tiên 10×obs[72] ≤0,10 m tại đầu quyết định t, issued ứng với t+1…t+10 (10 ms/mẫu), zero đủ ba trục sau chốt, terminal riêng. So hai nhánh trọn bản ghi trừ tên tới hết t, so đầu vào và B ở quyết định chốt. Tách B đánh dấu ngưỡng khỏi H đổi target. Đối chiếu bảng sau khi tính. Không nội suy yaw, tia hay lệnh. Chỉ dùng yaw và measured ở biên quyết định đã ghi.
Khoảng hở tick k là min trên đoạn XY từ k−1 tới k, so với phòng ±4 và hình chữ nhật trừ 0,23 m. Tính bằng chiếu các đỉnh và hai đầu, kiểm tra giao, chọn min đầu tiên, đối chiếu 2e−12 m. Ghi cả đầu mút và điểm gần nhất. Vi phạm nghiêm ngặt <0,100 m, nhóm liên tiếp, số đoạn ×10 ms là thời lượng các ô bị đánh dấu, không phải thời gian liên tục dưới ngưỡng. Hồi phục là tick đầu sau đoạn vi phạm. Tính d thật bằng chuẩn Euclid cuối tick. So chứng nhận ba đoạn đúng tọa độ plan với nền hình học trên, cả hai đầu, so riêng ≥0,100 và ≥0,11389 m không làm tròn.
G4 ghép i chẵn với i+1 chỉ để mô tả. Ba cửa sổ 10 tick trên H, dùng B khi trùng, vẫn lưu B riêng. A kết thúc ngay trước lần đầu dưới ngưỡng, đối chứng dùng cùng độ lệch so với cực tiểu riêng như ca chẵn. M kết thúc tại cực tiểu riêng toàn lượt, L tại t ngay trước áp dụng quyết định chốt. Nếu thiếu mốc thì N/A. Bổ sung tick đầu, cuối vi phạm, hồi phục, quyết định chốt, zero và terminal. Mỗi cửa sổ lưu mọi issued và các quyết định phủ nó. Ở đầu quyết định chiếu target B và issued cuối quyết định theo hướng tới đích và tới điểm gần nhất của hộp bằng yaw thật đã ghi, dấu dương là hướng tới. Tốc độ, sai lệch issued so với target theo trục (>1e−12), chạm biên thay đổi 0,005/0,005/0,01 mỗi tick (±1e−12), clip và tiến triển XY, d, khe. Không đồng nhất với trượt vật lý. LiDAR lấy min 72 sector từ obs, chỉ số 0…71 từ −180° bước 5°, nhân 8 m, không suy tia. Đuôi 9 gồm d/10, sin, cos tham chiếu ước lượng trong thân, twist đo và issued trước chia V=(0,25 0,20 0,80). Không dùng GT làm đầu vào. Vận tốc thân m/s, rad/s, XY thế giới m, yaw rad.
Toàn bộ 40 cặp dùng metrics.classify và protocol.md, qua khi x>xmax+0,23, quay lại khi sau đó x≤mốc, advance đồng thời tăng x và giảm d ≥0,25 từ lần qua đầu. Giữ cờ clean_applicable, so quay lại trong giao đủ điều kiện, báo riêng mọi mẫu số. Kiểm tra hold 101 mẫu, zone, đích, va chạm, OOB, chênh H−B của khe và sai số cuối. G1–G3 chỉ mô tả. Không quy nhân quả khi biến đồng thay đổi. Khóa bảng, nhận định, đề xuất và mã trước một tiến trình kiểm toán riêng cùng phiên. Không chạy lại. Thời gian tính từ BOOTTIME 203807,65, một luồng tính CPU 12, giới hạn theo yêu cầu C42. usage gồm Unix s, byte trống, inode trống, RSS cây byte, biểu kiến và cấp phát byte.

# PPO-C2-42 · 25/12/2026 · Phụ lục số liệu

Thứ tự plan.json, chỉ số 30–39 từ 0. Đơn vị mm và độ ở bảng này. x đầu −950, đích +950. Hộp rộng 200, biên ngoài ±3800. key là v41_G4_ii, nhiễu gắn cả key, seed và tick. Khe ba đoạn theo đúng route đã lưu.

| ii | phía | y đầu | yaw | y đích | x tâm | mép trong y | seed | ba khe mm |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 00 | top | -51.0 | -6 | 11.0 | 580.0 | 227.0 | 4018189823 | 1226.771773,486.000000,115.768709 |
| 01 | bottom | 54.0 | 7 | -13.0 | 582.0 | -231.0 | 1295853790 | 1230.085271,488.000000,115.467799 |
| 02 | top | -57.0 | -8 | 15.0 | 584.0 | 235.0 | 3331776786 | 1233.427484,490.000000,115.189803 |
| 03 | bottom | 60.0 | 9 | -17.0 | 586.0 | -239.0 | 1214981873 | 1236.798214,492.000000,114.934776 |
| 04 | top | -63.0 | -10 | 19.0 | 588.0 | 243.0 | 4127538388 | 1240.197266,494.000000,114.702771 |
| 05 | bottom | 66.0 | 11 | -21.0 | 590.0 | -247.0 | 474277782 | 1243.624443,496.000000,114.493832 |
| 06 | top | -69.0 | -12 | 23.0 | 592.0 | 251.0 | 877899599 | 1247.079551,498.000000,114.308002 |
| 07 | bottom | 72.0 | 13 | -25.0 | 594.0 | -255.0 | 4097640924 | 1250.562393,500.000000,114.145318 |
| 08 | top | -75.0 | -14 | 27.0 | 596.0 | 259.0 | 555586182 | 1254.072774,502.000000,114.005814 |
| 09 | bottom | 78.0 | 15 | -29.0 | 598.0 | -263.0 | 2325253531 | 1257.610500,504.000000,113.889517 |

## Diễn biến theo tick

Khe và sai số cuối mm. M là tick min đầu tiên. Cột dưới 100 ghi lần đầu / tổng số tick / tick ra lần đầu, dấu — là không có. Xem cases.json cho mọi khoảng, kể cả tái vi phạm. T là đầu quyết định tại ngưỡng, chỉ H chốt, Δ là tick đầu issued khác nhau.

| ii | nhánh | khe | M | dưới 100 | T | Δ | zero | hold | cuối | d cuối | qua | quay lại |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 00 | B | 64.3611 | 1208 | 1114 / 652 / 1328 | 1260 | 1261 | — | — | 2280 | 19.1828 | 1304 | — |
| 00 | H | 64.3611 | 1208 | 1114 / 267 / — | 1260 | 1261 | 1285 | 1379 | 1380 | 77.9325 | — | — |
| 01 | B | 90.8705 | 2231 | 1526 / 225 / 1539 | 1310 | 1311 | — | — | 2340 | 16.589 | 1148 | — |
| 01 | H | 202.753 | 1328 | — / 0 / — | 1310 | 1311 | 1335 | 1430 | 1430 | 90.1685 | 1148 | — |
| 02 | B | 68.8388 | 1210 | 1122 / 487 / 1319 | 1260 | 1261 | — | — | 2280 | 10.2529 | 1304 | — |
| 02 | H | 68.8388 | 1210 | 1122 / 259 / — | 1260 | 1261 | 1285 | 1379 | 1380 | 74.6831 | — | — |
| 03 | B | 99.2892 | 2117 | 2113 / 10 / 2123 | 1330 | 1331 | — | — | 2350 | 12.8564 | 1163 | — |
| 03 | H | 203.267 | 1347 | — / 0 / — | 1330 | 1331 | 1354 | 1449 | 1450 | 91.5026 | 1163 | — |
| 04 | B | 74.443 | 1212 | 1135 / 423 / 1304 | 1250 | 1251 | — | — | 2270 | 17.8785 | 1304 | — |
| 04 | H | 74.443 | 1212 | 1135 / 236 / — | 1250 | 1251 | 1275 | 1369 | 1370 | 84.4617 | — | — |
| 05 | B | 99.8659 | 1932 | 1931 / 5 / 1936 | 1330 | 1331 | — | — | 2350 | 26.2444 | 1175 | 1919 |
| 05 | H | 203.4834 | 1346 | — / 0 / — | 1330 | 1331 | 1353 | 1448 | 1450 | 93.3847 | 1175 | — |
| 06 | B | 75.7453 | 1212 | 1138 / 300 / 1304 | 1250 | 1251 | — | — | 2270 | 3.1317 | 1304 | — |
| 06 | H | 75.7453 | 1212 | 1138 / 233 / — | 1250 | 1251 | 1275 | 1369 | 1370 | 80.3385 | — | — |
| 07 | B | 113.5612 | 1646 | — / 0 / — | 1340 | 1341 | — | — | 2350 | 8.1571 | 1179 | — |
| 07 | H | 208.0702 | 1356 | — / 0 / — | 1340 | 1341 | 1363 | 1458 | 1460 | 98.8042 | 1179 | — |
| 08 | B | 71.7263 | 1211 | 1131 / 524 / 1318 | 1250 | 1251 | — | — | 2270 | 14.3153 | 1307 | 1746 |
| 08 | H | 71.7263 | 1211 | 1131 / 240 / — | 1250 | 1251 | 1275 | 1369 | 1370 | 76.787 | — | — |
| 09 | B | 107.4756 | 2232 | — / 0 / — | 1330 | 1331 | — | — | 2360 | 3.1243 | 1189 | 2106 |
| 09 | H | 217.1502 | 1347 | — / 0 / — | 1330 | 1331 | 1354 | 1449 | 1450 | 108.2515 | 1189 | — |

## Cửa sổ H, B trùng đến hết T

A trước khi vi phạm hoặc lệch tương ứng, M cuối cửa sổ tại min, L ngay trước chốt. Quyết định s cấp lệnh tại k cuối cửa sổ. XY và d thật tại k, yaw rad tại s. Khe và biến thiên khe, d trong 10 tick dùng mm. Sector thấp nhất và khoảng chuẩn hóa nhân 8 m tại s. Chiếu B lên hướng đích và hướng hộp tại s, đơn vị m/s. Số tick chạm biên thay đổi / lệch target chọn theo từng trục. M của bottom H xảy ra sau chốt nên chỉ đọc B như ứng viên.

| ii | mốc | k | s | xy m | yaw(s) | d | khe | Δkhe | Δd | sector/m | chiếu B | biên / lệch | tốc độ XY đầu,cuối |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 00 | A | 1113 | 1110 | 0.69504,-0.10329 | 0.23216 | 279.4062 | 100.6324 | -7.3157 | -13.8798 | 51/0.33284 | 0.13846,0.07129 | [0, 0, 0] / [0, 0, 0] | 0.14053,0.13994 |
| 00 | M | 1208 | 1200 | 0.80105,-0.04132 | 0.31711 | 157.87 | 64.3611 | -0.4265 | -13.0579 | 54/0.29541 | 0.13112,0.00323 | [0, 1, 4] / [0, 1, 4] | 0.13027,0.13144 |
| 00 | L | 1260 | 1250 | 0.86147,-0.01794 | 0.37138 | 93.141 | 74.5249 | 2.9501 | -12.3299 | 56/0.30189 | 0.12334,-0.02797 | [0, 0, 0] / [0, 0, 0] | 0.12360,0.12348 |
| 01 | A | 1233 | 1230 | 0.99288,0.14799 | -1.4616 | 166.6049 | 260.1858 | -5.1407 | -9.7936 | 27/0.49398 | 0.09657,0.05288 | [0, 1, 0] / [0, 1, 0] | 0.13255,0.12697 |
| 01 | L | 1310 | 1300 | 1.00241,0.06907 | -1.62227 | 97.3777 | 208.9832 | -8.0622 | -8.9159 | 27/0.44974 | 0.08935,0.08074 | [0, 1, 0] / [0, 1, 0] | 0.09422,0.09191 |
| 01 | M | 1328 | 1320 | 1.00117,0.06124 | -1.6657 | 90.1685 | 202.753 | -1.7798 | -2.0974 | 27/0.43429 | 0.07294,0.07288 | [9, 0, 10] / [9, 0, 10] | 0.04885,0.00000 |
| 02 | A | 1121 | 1120 | 0.70833,-0.09422 | 0.24268 | 265.1994 | 100.1135 | -6.8881 | -13.8201 | 52/0.33116 | 0.12743,0.06179 | [1, 0, 0] / [1, 0, 0] | 0.13994,0.13380 |
| 02 | M | 1210 | 1200 | 0.80723,-0.03725 | 0.31606 | 152.0341 | 68.8388 | -0.2765 | -13.0722 | 54/0.29968 | 0.13087,0.00400 | [0, 1, 4] / [0, 1, 4] | 0.13003,0.13106 |
| 02 | L | 1260 | 1250 | 0.86525,-0.01496 | 0.36908 | 89.8899 | 78.4478 | 2.921 | -12.3362 | 56/0.30737 | 0.12334,-0.02783 | [0, 0, 0] / [0, 0, 0] | 0.12405,0.12336 |
| 03 | A | 1258 | 1250 | 1.00151,0.13671 | -1.47491 | 162.1116 | 260.6177 | -5.5207 | -9.4001 | 27/0.49877 | 0.09442,0.05565 | [0, 1, 0] / [0, 1, 0] | 0.12975,0.12460 |
| 03 | L | 1330 | 1320 | 1.00242,0.06599 | -1.63684 | 98.157 | 209.4761 | -8.6728 | -9.0055 | 27/0.44852 | 0.09194,0.08975 | [2, 4, 0] / [2, 4, 0] | 0.09292,0.09195 |
| 03 | M | 1347 | 1340 | 0.99976,0.05979 | -1.67802 | 91.5026 | 203.267 | -1.6231 | -1.8689 | 28/0.43526 | 0.07182,0.07240 | [9, 2, 10] / [9, 2, 10] | 0.04625,0.00000 |
| 04 | A | 1134 | 1130 | 0.72660,-0.08510 | 0.24941 | 246.4619 | 100.365 | -6.3391 | -13.5483 | 52/0.33298 | 0.12730,0.05892 | [2, 0, 0] / [2, 0, 0] | 0.14032,0.12856 |
| 04 | M | 1212 | 1210 | 0.81265,-0.03476 | 0.31673 | 147.4975 | 74.443 | -0.8899 | -12.9417 | 55/0.30562 | 0.13047,-0.00014 | [0, 1, 2] / [0, 1, 2] | 0.12984,0.13057 |
| 04 | L | 1250 | 1240 | 0.85723,-0.01755 | 0.34645 | 99.7141 | 80.3999 | 2.6197 | -12.3466 | 56/0.30827 | 0.12341,-0.02504 | [0, 0, 0] / [0, 0, 0] | 0.12431,0.12350 |
| 05 | A | 1268 | 1260 | 0.99911,0.12682 | -1.48438 | 155.7641 | 255.0674 | -5.7455 | -9.4409 | 27/0.493 | 0.09489,0.05828 | [0, 1, 0] / [0, 1, 0] | 0.12874,0.12220 |
| 05 | L | 1330 | 1320 | 0.99839,0.06655 | -1.62023 | 100.0284 | 209.788 | -9.0362 | -9.1649 | 27/0.45266 | 0.09231,0.09148 | [1, 3, 0] / [1, 3, 0] | 0.09317,0.09274 |
| 05 | M | 1346 | 1340 | 0.99546,0.06057 | -1.66088 | 93.3847 | 203.4834 | -2.0631 | -2.319 | 28/0.43736 | 0.07197,0.07194 | [9, 3, 10] / [9, 3, 10] | 0.05228,0.00000 |
| 06 | A | 1137 | 1130 | 0.73300,-0.07658 | 0.25032 | 238.7605 | 100.135 | -6.0952 | -13.1895 | 52/0.33463 | 0.12721,0.05923 | [2, 0, 0] / [2, 0, 0] | 0.14039,0.12853 |
| 06 | M | 1212 | 1210 | 0.81608,-0.02843 | 0.31755 | 143.4552 | 75.7453 | -0.9638 | -12.963 | 55/0.30757 | 0.13055,0.00020 | [0, 1, 2] / [0, 1, 2] | 0.13018,0.13067 |
| 06 | L | 1250 | 1240 | 0.86063,-0.01091 | 0.34783 | 95.5926 | 81.2387 | 2.4184 | -12.3528 | 56/0.31028 | 0.12347,-0.02302 | [0, 0, 0] / [0, 0, 0] | 0.12449,0.12349 |
| 07 | A | 1281 | 1280 | 1.00600,0.12275 | -1.50879 | 158.0049 | 259.9348 | -6.014 | -9.1639 | 27/0.49062 | 0.09049,0.06328 | [0, 1, 0] / [0, 1, 0] | 0.12203,0.11470 |
| 07 | L | 1340 | 1330 | 0.99927,0.06814 | -1.62393 | 105.3705 | 214.533 | -9.3305 | -9.2027 | 28/0.45583 | 0.09272,0.09388 | [0, 2, 0] / [0, 2, 0] | 0.09112,0.09417 |
| 07 | M | 1356 | 1350 | 0.99575,0.06258 | -1.66439 | 98.8042 | 208.0702 | -2.0849 | -2.236 | 28/0.43961 | 0.07357,0.07366 | [9, 5, 10] / [9, 5, 10] | 0.05273,0.00000 |
| 08 | A | 1130 | 1120 | 0.72714,-0.07001 | 0.2443 | 243.06 | 100.4757 | -6.8727 | -13.8512 | 52/0.33761 | 0.13877,0.07021 | [0, 0, 0] / [0, 0, 0] | 0.14055,0.14057 |
| 08 | M | 1211 | 1210 | 0.81633,-0.01769 | 0.32246 | 140.9425 | 71.7263 | -0.8081 | -12.7328 | 55/0.30226 | 0.12952,-0.00163 | [0, 1, 1] / [0, 1, 1] | 0.12822,0.13008 |
| 08 | L | 1250 | 1240 | 0.86199,0.00007 | 0.35322 | 92.0393 | 77.3019 | 2.3812 | -12.3527 | 56/0.30655 | 0.12355,-0.02274 | [0, 0, 0] / [0, 0, 0] | 0.12422,0.12366 |
| 09 | A | 1266 | 1260 | 0.98862,0.14026 | -1.4535 | 173.6143 | 267.075 | -5.6638 | -10.1112 | 27/0.50251 | 0.10043,0.05692 | [0, 1, 1] / [0, 1, 1] | 0.13809,0.13262 |
| 09 | L | 1330 | 1320 | 1.00112,0.07414 | -1.58453 | 115.1108 | 223.3687 | -8.5271 | -8.9838 | 27/0.46324 | 0.09104,0.08742 | [1, 4, 0] / [1, 4, 0] | 0.09308,0.09105 |
| 09 | M | 1347 | 1340 | 0.99936,0.06735 | -1.62573 | 108.2515 | 217.1502 | -1.7855 | -2.1021 | 28/0.44918 | 0.07223,0.07169 | [9, 0, 10] / [9, 0, 10] | 0.04788,0.00000 |

## Chi tiết tín hiệu H

Mỗi dòng ở đầu quyết định s. obs[72:81] theo method.md. μ trùng clip, đơn vị chuẩn hóa. B và target chọn theo vx, vy m/s, wz rad/s. issued(k) tại tick cuối cửa sổ hoặc tick đầu sau chốt. Tất cả issued của cửa sổ và dữ liệu B trong signals.json.

| ii | mốc | s | k | obs[72:81] | μ | B | target | issued(k) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 00 | M | 1200 | 1208 | 0.01714,0.11906,0.99289,0.52116,0.11252,0.09138,0.51450,0.10329,0.09902 | 0.52335,0.06270,0.15136 | 0.13084,0.01254,0.12109 | 0.13084,0.01254,0.12109 | 0.13084,0.01254,0.12109 |
| 00 | L | 1250 | 1260 | 0.01081,0.09311,0.99566,0.49725,-0.00922,0.13513,0.49438,-0.00484,0.12986 | 0.49392,-0.00111,0.12718 | 0.12348,-0.00022,0.10174 | 0.12348,-0.00022,0.10174 | 0.12348,-0.00022,0.10174 |
| 00 | A | 1110 | 1113 | 0.02880,0.24558,0.96938,0.54040,0.22616,0.14871,0.52830,0.24011,0.14397 | 0.52829,0.23132,0.13858 | 0.13207,0.04626,0.11086 | 0.13207,0.04626,0.11086 | 0.13207,0.04626,0.11086 |
| 00 | T | 1260 | 1261 | 0.00957,0.09438,0.99554,0.49891,0.00412,0.13181,0.49392,-0.00111,0.12718 | 0.48424,-0.00564,0.10175 | 0.12106,-0.00113,0.08140 | 0.00000,0.00000,0.00000 | 0.11848,0.00000,0.09174 |
| 01 | M | 1320 | 1328 | 0.00923,-0.56367,0.82600,0.16100,0.01061,-0.18161,0.15541,0.00000,-0.17771 | 0.24012,-0.21121,-0.32350 | 0.06003,-0.04224,-0.25880 | 0.00000,0.00000,0.00000 | 0.00000,0.00000,-0.06217 |
| 01 | L | 1300 | 1310 | 0.01067,-0.54861,0.83608,0.36940,-0.08399,-0.29739,0.37233,-0.07293,-0.30071 | 0.35541,-0.11750,-0.30271 | 0.08885,-0.02350,-0.24217 | 0.08885,-0.02350,-0.24217 | 0.08885,-0.02350,-0.24217 |
| 01 | A | 1230 | 1233 | 0.01678,-0.37847,0.92561,0.48748,0.24918,-0.25190,0.49088,0.25051,-0.26262 | 0.47671,0.21899,-0.27259 | 0.11918,0.04380,-0.21807 | 0.11918,0.04380,-0.21807 | 0.11918,0.04380,-0.21807 |
| 01 | T | 1310 | 1311 | 0.00982,-0.55583,0.83129,0.34689,-0.11117,-0.29585,0.35541,-0.11750,-0.30271 | 0.31232,-0.23535,-0.29086 | 0.07808,-0.04707,-0.23269 | 0.00000,0.00000,0.00000 | 0.08385,-0.01850,-0.23217 |
| 02 | M | 1200 | 1210 | 0.01672,0.11717,0.99311,0.51242,0.09568,0.09794,0.51254,0.11059,0.09549 | 0.52186,0.06258,0.15034 | 0.13047,0.01252,0.12027 | 0.13047,0.01252,0.12027 | 0.13047,0.01252,0.12027 |
| 02 | L | 1250 | 1260 | 0.01040,0.08156,0.99667,0.49398,-0.00839,0.13106,0.49621,-0.00356,0.12605 | 0.49344,-0.00507,0.12279 | 0.12336,-0.00101,0.09823 | 0.12336,-0.00101,0.09823 | 0.12336,-0.00101,0.09823 |
| 02 | A | 1120 | 1121 | 0.02690,0.22973,0.97326,0.53956,0.22505,0.13515,0.52882,0.22938,0.13776 | 0.48771,0.20736,0.14185 | 0.12193,0.04147,0.11348 | 0.12193,0.04147,0.11348 | 0.12721,0.04147,0.11348 |
| 02 | T | 1260 | 1261 | 0.00918,0.08336,0.99652,0.49002,-0.00590,0.11892,0.49344,-0.00507,0.12279 | 0.48395,-0.01234,0.09773 | 0.12099,-0.00247,0.07818 | 0.00000,0.00000,0.00000 | 0.11836,0.00000,0.08823 |
| 03 | M | 1340 | 1347 | 0.00880,-0.54557,0.83807,0.12360,0.00540,-0.16935,0.12054,0.00000,-0.16327 | 0.23722,-0.20992,-0.31230 | 0.05930,-0.04198,-0.24984 | 0.00000,0.00000,0.00000 | 0.00000,0.00000,-0.06061 |
| 03 | L | 1320 | 1330 | 0.01030,-0.55113,0.83442,0.36235,-0.09733,-0.30389,0.36242,-0.10305,-0.30042 | 0.32054,-0.22550,-0.28827 | 0.08013,-0.04510,-0.23061 | 0.08013,-0.04510,-0.23061 | 0.08013,-0.04510,-0.23061 |
| 03 | A | 1250 | 1258 | 0.01628,-0.39345,0.91935,0.47931,0.23995,-0.26807,0.48497,0.23098,-0.26547 | 0.47126,0.20282,-0.27611 | 0.11781,0.04056,-0.22089 | 0.11781,0.04056,-0.22089 | 0.11781,0.04056,-0.22089 |
| 03 | T | 1330 | 1331 | 0.00939,-0.54906,0.83578,0.33326,-0.22382,-0.29168,0.32054,-0.22550,-0.28827 | 0.29671,-0.29173,-0.28002 | 0.07418,-0.05835,-0.22401 | 0.00000,0.00000,0.00000 | 0.07513,-0.04010,-0.22061 |
| 04 | M | 1210 | 1212 | 0.01484,0.09178,0.99578,0.50808,0.11429,0.09720,0.51258,0.10452,0.08419 | 0.51989,0.06221,0.13572 | 0.12997,0.01244,0.10858 | 0.12997,0.01244,0.10858 | 0.12997,0.01244,0.08735 |
| 04 | L | 1240 | 1250 | 0.01102,0.06247,0.99805,0.50336,0.00093,0.12879,0.49724,0.00188,0.12112 | 0.49396,-0.00840,0.11706 | 0.12349,-0.00168,0.09364 | 0.12349,-0.00168,0.09364 | 0.12349,-0.00168,0.09364 |
| 04 | A | 1130 | 1134 | 0.02502,0.21737,0.97609,0.52739,0.23293,0.13429,0.52990,0.23127,0.13019 | 0.48655,0.20807,0.13332 | 0.12164,0.04161,0.10665 | 0.12164,0.04161,0.10665 | 0.12164,0.04161,0.10665 |
| 04 | T | 1250 | 1251 | 0.00978,0.06103,0.99814,0.49017,-0.01243,0.11907,0.49396,-0.00840,0.11706 | 0.49309,-0.01131,0.11467 | 0.12327,-0.00226,0.09174 | 0.00000,0.00000,0.00000 | 0.11849,0.00000,0.08364 |
| 05 | M | 1340 | 1346 | 0.00934,-0.51355,0.85806,0.11655,-0.00670,-0.15731,0.11456,0.00000,-0.16038 | 0.24750,-0.19031,-0.30687 | 0.06188,-0.03806,-0.24550 | 0.00000,0.00000,0.00000 | 0.00000,0.00000,-0.06830 |
| 05 | L | 1320 | 1330 | 0.01085,-0.53399,0.84549,0.35004,-0.17075,-0.27893,0.34917,-0.16289,-0.28098 | 0.31456,-0.24583,-0.28538 | 0.07864,-0.04917,-0.22830 | 0.07864,-0.04917,-0.22830 | 0.07864,-0.04917,-0.22830 |
| 05 | A | 1260 | 1268 | 0.01609,-0.40152,0.91585,0.47413,0.24285,-0.27091,0.48149,0.22826,-0.26651 | 0.46489,0.18878,-0.27211 | 0.11622,0.03776,-0.21769 | 0.11622,0.03776,-0.21769 | 0.11622,0.03776,-0.21769 |
| 05 | T | 1330 | 1331 | 0.00993,-0.52240,0.85270,0.31674,-0.23718,-0.28807,0.31456,-0.24583,-0.28538 | 0.30412,-0.27956,-0.27886 | 0.07603,-0.05591,-0.22309 | 0.00000,0.00000,0.00000 | 0.07364,-0.04417,-0.21830 |
| 06 | M | 1210 | 1212 | 0.01448,0.09618,0.99536,0.50104,0.09914,0.08702,0.51384,0.10542,0.08617 | 0.52040,0.06090,0.13799 | 0.13010,0.01218,0.11039 | 0.13010,0.01218,0.11039 | 0.13010,0.01218,0.08893 |
| 06 | L | 1240 | 1250 | 0.01064,0.06892,0.99762,0.49357,0.01015,0.13124,0.49791,0.00880,0.12230 | 0.49394,-0.00145,0.11806 | 0.12349,-0.00029,0.09445 | 0.12349,-0.00029,0.09445 | 0.12349,-0.00029,0.09445 |
| 06 | A | 1130 | 1137 | 0.02477,0.21411,0.97681,0.53374,0.24185,0.13724,0.53045,0.23036,0.12902 | 0.48661,0.20743,0.13139 | 0.12165,0.04149,0.10511 | 0.12165,0.04149,0.10511 | 0.12165,0.04149,0.10511 |
| 06 | T | 1250 | 1251 | 0.00941,0.06685,0.99776,0.49486,-0.00392,0.11448,0.49394,-0.00145,0.11806 | 0.49503,-0.00518,0.11653 | 0.12376,-0.00104,0.09322 | 0.00000,0.00000,0.00000 | 0.11849,0.00000,0.08445 |
| 07 | M | 1350 | 1356 | 0.00847,-0.48903,0.87227,0.10388,-0.01455,-0.16914,0.10559,-0.02528,-0.15897 | 0.25665,-0.18775,-0.29333 | 0.06416,-0.03755,-0.23466 | 0.00000,0.00000,0.00000 | 0.00000,0.00000,-0.06717 |
| 07 | L | 1330 | 1340 | 0.01000,-0.53238,0.84650,0.31592,-0.23409,-0.30065,0.31860,-0.22132,-0.29205 | 0.30559,-0.27528,-0.28397 | 0.07640,-0.05506,-0.22717 | 0.07640,-0.05506,-0.22717 | 0.07640,-0.05506,-0.22717 |
| 07 | A | 1280 | 1281 | 0.01431,-0.44115,0.89743,0.46278,0.19565,-0.27219,0.46155,0.17664,-0.27202 | 0.44249,0.12937,-0.27924 | 0.11062,0.02587,-0.22339 | 0.11062,0.02587,-0.22339 | 0.11062,0.03033,-0.22339 |
| 07 | T | 1340 | 1341 | 0.00907,-0.50713,0.86187,0.29842,-0.30210,-0.28400,0.30559,-0.27528,-0.28397 | 0.30258,-0.29338,-0.26965 | 0.07565,-0.05868,-0.21572 | 0.00000,0.00000,0.00000 | 0.07140,-0.05006,-0.21717 |
| 08 | M | 1210 | 1211 | 0.01465,0.10116,0.99487,0.51537,0.08138,0.09589,0.50826,0.08592,0.08754 | 0.51804,0.04601,0.14160 | 0.12951,0.00920,0.11328 | 0.12951,0.00920,0.11328 | 0.12951,0.01218,0.08003 |
| 08 | L | 1240 | 1250 | 0.01082,0.07654,0.99707,0.50130,-0.00889,0.12846,0.49682,0.00848,0.12372 | 0.49464,-0.00475,0.12314 | 0.12366,-0.00095,0.09852 | 0.12366,-0.00095,0.09852 | 0.12366,-0.00095,0.09852 |
| 08 | A | 1120 | 1130 | 0.02629,0.23262,0.97257,0.52967,0.23507,0.12343,0.52706,0.24453,0.13577 | 0.53080,0.23192,0.12999 | 0.13270,0.04638,0.10399 | 0.13270,0.04638,0.10399 | 0.13270,0.04638,0.10399 |
| 08 | T | 1250 | 1251 | 0.00960,0.07655,0.99707,0.48254,0.00191,0.11884,0.49464,-0.00475,0.12314 | 0.49320,-0.00267,0.11833 | 0.12330,-0.00053,0.09467 | 0.00000,0.00000,0.00000 | 0.11866,0.00000,0.08852 |
| 09 | M | 1340 | 1347 | 0.00934,-0.52104,0.85353,0.14082,0.00680,-0.16710,0.13116,0.00000,-0.16382 | 0.25198,-0.18087,-0.32239 | 0.06299,-0.03617,-0.25791 | 0.00000,0.00000,0.00000 | 0.00000,0.00000,-0.06106 |
| 09 | L | 1320 | 1330 | 0.01084,-0.52607,0.85044,0.36354,-0.09086,-0.27801,0.36630,-0.08324,-0.28449 | 0.33116,-0.18942,-0.28882 | 0.08279,-0.03788,-0.23106 | 0.08279,-0.03788,-0.23106 | 0.08279,-0.03788,-0.23106 |
| 09 | A | 1260 | 1266 | 0.01615,-0.33360,0.94271,0.50047,0.27912,-0.23034,0.50366,0.28350,-0.24124 | 0.48862,0.25814,-0.25464 | 0.12216,0.05163,-0.20371 | 0.12216,0.05163,-0.20371 | 0.12216,0.05163,-0.20371 |
| 09 | T | 1330 | 1331 | 0.00995,-0.52386,0.85180,0.33184,-0.19919,-0.29051,0.33116,-0.18942,-0.28882 | 0.31500,-0.25070,-0.28288 | 0.07875,-0.05014,-0.22630 | 0.00000,0.00000,0.00000 | 0.07779,-0.03288,-0.22106 |
