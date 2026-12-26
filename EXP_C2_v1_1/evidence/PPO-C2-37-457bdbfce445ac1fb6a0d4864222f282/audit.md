# PPO-C2-37 • Kiểm tra độc lập ngày 24/12/2026

**SUPPORTED_IN_THIS_SAMPLE về dữ liệu.** B đạt 80/80, gồm 64/64 cảnh vật cản sau advance. Không thấy bất đồng làm đổi kết quả trong phạm vi kiểm tra. Kết luận toàn job còn phụ thuộc kiểm tra cuối về quyền, thời gian, tài nguyên và bất biến lịch sử của tiến trình chính. Nếu vi phạm, áp dụng INCONCLUSIVE.

## Phạm vi và nguồn

AUDIT_STATIC ngoại tuyến, chỉ ghi mới audit.md theo chỉ định. Đọc phần liên quan của Architecture DOCX, AGENTS.md, plan, registry, ledger, phương pháp, mã phân tích, bảng và báo cáo C2-37. Đối chiếu C2-35-R2 config.json, evaluate1.py, base.py, nguồn verify.py, C2-18-R1 round1/proxy.py và metrics.py cùng log đã khóa. Đây là proxy 2D, đích cố định, cùng seed 3516, 16 key × 5 cảnh trên từng nhánh. Không suy rộng sang LocalReference của Nav2 hay các mẫu độc lập.

Đã dùng taskset -c 2 python3 -B - qua stdin, chỉ thư viện chuẩn. SHA-256 manifest trước audit fbb18badaace4e1cb518511d3ae64edbc0132b518a2c1a4284719b10daa5f895 khớp 11 mục, pre và code khớp 2 và 3 mục. Kiểm lại 154/154 đường dẫn files của inputs.json, gồm băm dữ liệu thô JSONL khi đọc một lượt và băm byte tệp nén, không nạp model. Manifest C2-36 và C2-35-R2 khớp 19 và 32 mục. mtime phù hợp thứ tự khóa phương pháp trước CSV. SHA và mtime không tự chứng minh lịch sử chưa từng bị sửa. Không truy vấn bridge.

## Kiểm tra và kết quả

Tự tính từ đầu mỗi tiền tố đo đến t = 10(n−1), n bắt đầu từ 1. Cộng có thứ tự các đóng góp X,Y từ vận tốc trung bình từng cặp và góc giữa khoảng 0,1 s, dùng start và goal từ config. Không chuyển estimate giữa các quyết định. Zero đầu kỳ. Tách 10 × float32 khoảng cách chuẩn hóa, khóa lần đầu ≤ 0,10 m. Issued chỉ dùng kiểm 36 byte little endian cùng reference và measured. Trường measured hiện tại chỉ có hiệu lực ở quyết định kế. Việc start trùng pose ở reset có căn cứ CASES và config. GT, nhãn và action không tham gia xác định lần đầu.

Khớp đuôi A 19.146/19.146 và B 18.016/18.016. Khớp SHA obs/input cùng 37.002 liên kết next nội kỳ. Kiểm epoch, sự kiện reset và số thứ tự quyết định, tick, điểm cuối đoạn, terminal, episodes.json và per_key.csv. Sau khi khóa lần đầu mới chấm XY tại t, tìm lại zone, pass và advance theo hai điều kiện tiến 0,25 m của metrics. Kiểm t > advance khi có vật cản và terminal thật − t ≥ 150 tick. Không thay mốc terminal bằng giới hạn 300 quyết định. Đối chiếu toàn bộ 160 dòng CSV, dung sai dưới 1e-12 cho đối chiếu số thực, không nới ngưỡng. Tính lại 506 trường thống kê tổng và theo nhóm cùng các đếm ghép cặp, không lệch.

- B có 9.828 quyết định trước lần đầu, min 0,100014694 m. Không có kích hoạt ngoài vùng, trước vùng, sớm theo advance, muộn hoặc bỏ lỡ. Trung vị kích hoạt 11,90 s, sau zone 0,50 s. Tối thiểu sau advance 2,10 s, còn 10,10 s, biên vùng thật 37,263 mm. Lịch sử B vẫn 80 stuck, không có goal. Kiểm lại 32/32 cảnh top B có gap nhỏ hơn và zone muộn hơn A.
- A mô tả đạt 79/80, sau advance 63/64. A_v35_o4_C1_bottom có min 0,122369220 m qua 297 quyết định dù kết thúc goal. Có 79 cặp đạt cả hai, một cặp chỉ B.

## Giới hạn và trạng thái

Không có vector 81 số để tái băm toàn bộ hoặc xác thực riêng scan. Không phục hồi Decimal gốc từ XY đã xuất. Không xác minh độc lập các số quãng đường C2-36 dẫn lại từ bridge. Dữ liệu chỉ cho thấy thời điểm thỏa điều kiện trên đường cũ. Thiếu bằng chứng về khả năng dừng, giữ, khoảng hở sau can thiệp và hành vi mới.

resources.txt có 36 mẫu từ 115,64 đến 255,90 s, RSS cao nhất trong mẫu 749.136 KiB, tối thiểu 2.579.410.944 byte và 5.645.236 inode trống. Trước audit.md các tệp S+D chiếm 159.744 byte cấp phát. Thiếu quan sát liên tục, đầu kỳ và phần sau bảng này. Giao tiến trình chính đối chiếu giám sát đến cuối. Không chạy source, test, build, train, inference, replay, mô phỏng hay runtime. Không thay đổi trong Git nên không có diff để kiểm. Evidence ngoại tuyến, RUNTIME_NOT_APPROVED.

## PLAN_UPDATE_PROPOSAL

PPO-C2-37, HEAD tách rời e9e1cc0244e0026d36d6957ee98b175b567da573, không commit mới. Đủ đối chiếu log đã khóa. Chờ kiểm cuối toàn job và quyết định riêng của Owner trước mọi thay đổi hành vi. Không sửa plan hay ledger.
