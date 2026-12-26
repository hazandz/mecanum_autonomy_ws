# PPO-C2-46 · Đánh giá cuối trong proxy Python 2D · 26/12/2026

**SUPPORTED_IN_THIS_PROSPECTIVE_SAMPLE**. Đủ 40/40 lượt qua cổng chính và bổ sung. Khe thấp nhất 108,503 mm, dư 8,503 mm. Chỉ 17/40 có lệnh zero liên tục đủ 1 s. Không cấp phép runtime.

## 1. Phạm vi và danh tính

OFFLINE_IMPLEMENTATION theo phê duyệt một đợt nghiên cứu Python 2D. Job `b32e92c3a2740ee671cb2ab43954ca29`, yêu cầu `PPO-C2-46-20261226-FINAL-ROBUSTNESS-01`, SHA-256 của JSON gọn [lane, request_id, brief] là `43dd357947e2d4f0fcf6642bb1eb55d2172bf9438ca17c9aecd60b49adea8648`. Bridge PID 98480, phiên c06533c520f3d132, worker 137556, lane PPO `/home/hazan/codex-lanes/PPO`. Đã đối chiếu SQLite chỉ đọc, liên kết log, PID cha, thời điểm bắt đầu, cwd, danh sách worktree và Git trước/sau. Nạp và chạy ở PID 138926, kiểm toán duy nhất ở PID 138991, SID 138991, cùng worker và phiên điều phối. Độc lập theo tiến trình và phương pháp tính, không có người duyệt ngoài.

## 2. Tệp và khả năng truy xuất

- Mã cô lập `/home/hazan/ppo_experiments/EXP_C2_v1_1/PPO_C2_46_b32e92c3a2740ee671cb2ab43954ca29/`. Các tệp gồm audit.py, check.py, design.py, env.sh, forensic.py, harness.diff, interpretation.md, inventory.py, meter.py, method.py, numeric.py, once.py, pins.py, precision.py, protocol.md, score.py, seal.py, smoke.py, support.py.
- Bằng chứng `/home/hazan/ppo_experiments/EXP_C2_v1_1/evidence/PPO-C2-46-b32e92c3a2740ee671cb2ab43954ca29/`. Danh sách chi tiết và băm trong freeze.sha256, manifest.sha256, audit.sha256, delivery.sha256. Mốc trước và sau trong before.json, after.json. Không sửa tệp cũ. Dữ liệu đầu vào tham chiếu qua inputs.json.
- Đã đọc Architecture DOCX, AGENTS.md, PROJECT_EXECUTION_PLAN.md, CANONICAL_SOURCE_REGISTRY.md, PROJECT_PROGRESS_LEDGER.md, nguồn và hợp đồng R1, lịch sử cấu hình và bản ghi đã ghim. Bảng dưới nhóm các băm dùng để kiểm tra lại.

| Tệp | SHA-256 |
| --- | --- |
| freeze.sha256 | 86db2f2bf48e80f75cf6db383b2e42736689a20392c5bf68639950c6a97be927 |
| manifest.sha256 | 0dd602d61b19c7dc1c57e6f6b2d0e0b2d07011677ed8fd424f671c7e71393816 |
| audit.sha256 | c212bf54634479f026a266f24ecb25ea8abd78a76520830de44ec6869ea96910 |
| lock.json | 56ed9570cae2cceccc39f72994cb3eabb71777f7edec831aacfb23ecbc77a071 |
| plan.json | dd724c8a00036827cdf16a6ba0b599da55c760568aa639a6ee99f4669ac5e3e5 |
| forensic.json | 540f55478bf444d142b2e80e61b953fab3fdd2b9c190cf90cadb4764f9a74d2b |
| inventory.json | 352cbcb6026076c1c2b444c4e61593653e270c4c3744172fe910ad4974252c03 |
| inputs.json | 633ce01cbda2b4d4026cefd1a96f7403dd162a601c99ae46d1b30f5df248fdd5 |
| result.json | 673ebd8fe5551c160e1491ae9d9ffbe9324e28ecaaa91f875ab8f03f7bea47fc |
| rows.csv | 0d997c277069852b11d55221d6fc9542495f19ed7b78ee9480e0822cd297150e |
| groups.json | 62a8e7e16d06458cf0308c574bda98524933d100b35c3fb165bb8b27edfaf486 |
| issues.json | 3c81399d3cf4fdb176bb0d6de57642880c7e293f18d227763b4ea0d855658ffd |
| after.json | 2792b5bed17a67be57d78785acc363923076d93cc3d81d4b06614978e3c322f3 |
| PPO_C2_45_R1_e/once.py | 85cd572a321896b6f68c992b8f7a04fc362bba9c64b89ebabd1522eee8fefb46 |
| PPO_C2_45_R1_e/precision.py | 9e989dc1c993bf76af4f590e9f3bd817098fe2a7578af1d8cb66254b36af6a80 |
| PPO_C2_44_5736/clearance.py | 6ca4adf3b3a84f0f2787e911e90ccceda43712febe1a0e59b03e825a23d66f6a |
| round1/proxy.py | dd0159c370baded626fc475e3994d80ad52375f230521eac726c104e165de68b |
| round1/geometry.py | 7c396d3733cbaabfe6c62696354c7186a0c23a93b5791a741180c998fbd23fac |
| round1/metrics.py | f09486b589e39df3d03cf53a594452f207d71eddefe761bd5d1e0c3e8d238b0d |
| PPO_C2_35_R2_1/evaluate1.py | 66546c4c4aa14ad069d23d5ccf33280a0ee2ec9276d1c89504032b6fe62851d9 |
| PPO_C2_39_936a/candidate.py | 9d6256f0bea760401788dfac2736e74a5e11ada5ab7ebdd211f19bd4baf94ff1 |
| PPO_C2_45_R1_e/score.py | 2e15e641ac7b032fe49f6e60cf6e1ba7255cb7250fe10b8e42a61757060f875e |

## 3. Authority, hợp đồng và kiểm tra nguồn

Architecture tiếp tục là authority. Đây là nghiên cứu cô lập ngoài tích hợp. C45-R1 dùng đúng bản sửa namespace globals() trong once.py. Bản sao precision.py đồng nhất theo byte. Không thay đổi quy tắc lựa chọn, tham số, R1, bộ giới hạn, quan sát, decoder, reward, reset hoặc tiêu chí. B.zip `4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6`, dấu vân tay tensor trước và sau `1a22b370c3d3ef92318b83edfdbf7b28e2cae205ab9135ba6b50c69e0fc58e8a`. Không optimizer, không cập nhật trọng số. B tính tất định từ obs81, có vy khác 0 trong cả 5.493 quyết định. Bộ chọn dùng quan sát hợp lệ, B, epoch và tick. C44 dùng scan và issued trước từ obs, sau bộ chọn, trước decode và limiter. Chốt ép mục tiêu zero, vẫn phanh qua limiter. Không có lệnh tái tăng từ zero sau chốt. Không thấy đường đưa pose thật, bản ghi lịch sử hay nhiễu tương lai vào lựa chọn. Pose thật thuộc mô phỏng cảm biến và đánh giá. Bản ghi gồm trace.gz, extra.gz, guard.gz, hold.gz, events.jsonl, last.jsonl và episodes.jsonl. Không tái suy luận để chứng minh từng đầu ra B. Kiểm tra qua mã, đầu vào, chuỗi băm, giá trị ghi, clip, decode, lệnh và tính bất biến trọng số.

Đối chiếu trước và sau cho 2.366 phụ thuộc, 25 manifest và 18 lock, tập 2.576 pin C45-R1 có băm `879f6fe01253fb1a0ec2bf8288ec3cbb052eb4fe27c4edff09473f64152bdce6`, mở rộng thành 2647 tệp với băm `44348089a5c3848ff309ca1104177c55bb1b0fa5244e0fdc688f4884b123f1e5`. Đối chiếu cả 40 thành viên delivery C45-R1, bản vá và bằng chứng tài nguyên. Các băm cũ, định danh và bản ghi gốc nằm ở inputs.json, before.json và lock.json. Không nâng mức chấp thuận R1.

## 4. Kết quả kiểm tra và đánh giá

### 4.1. 11 quyết định C45-R1

Dữ liệu chi tiết trong forensic.json gồm obs, ứng viên, các lựa chọn và lệnh từng tick. Không gọi policy hay chạy lại động học. Tính cận bằng tích phân dự báo vô hướng 10 tick đích và 50 tick phanh, kiểm tra cận trong guard.gz, sai khác lớn nhất 5,56×10⁻¹⁷ m. Khe thực theo khoảng cách đoạn tới tường hoặc hộp trừ bán kính. Bốn lần approach có 11 phương án, bảy lần stop/latched chỉ xét zero. Không có phương án đạt cận trong tập thực sự được xét. Tổng 1,10 s quyết định bị chặn, 3/16 lượt.
- 00_00_ref có 9 quyết định từ tick 1330 đến 1410. Từ divert cận 100,095 mm sang blocked, issued về zero ở 1335. Chốt ở 1360, không phục hồi cận trước terminal. Khi đứng yên, cận 99,209 mm và khe thực 104,898 mm. Với zero tại chỗ, cận dùng min LiDAR trừ 230 mm và 7,101 mm dự phòng. Đây là trường hợp cụ thể mà trừ dự phòng đưa cận xuống dưới ngưỡng.
- 06_00_ref bị chặn ngay khi chốt tại 1320, về zero ở 1328. 06_00_yaw bị chặn khi tiếp cận tại 1310, về zero ở 1318, chưa chốt đến terminal. Cả hai có phương án đạt cận ngay quyết định kế tiếp. Hold chính thức đạt tại 1413, 1422, 1436 tương ứng.
- C44 chỉ bị chặn tại 00_00_yaw, tick 1240. Trên 16 điều kiện phụ thuộc, can thiệp đổi lệnh từ 111 lên 176, khe giảm 10/16, thấp nhất từ 105,881 xuống 104,898 mm. Sai số cuối từ 71,583–87,389 về 3,312–20,702 mm. Giữ 50 mm từ 0 lên 16 lượt. Zero ≥1 s từ 4 lên 6 lượt, khoảng zero từ 0,94–1,04 s sang 0,02–1,02 s.
Tồn tại bước đang đạt cận mà bước sau không còn phương án được chứng nhận. Không có bảo đảm khả thi đệ quy. Thiếu cận 0,077–0,885 mm lớn hơn sai số tái tính. Chưa tách được ảnh hưởng của lấy mẫu góc, đo đạc, dự báo và thay đổi quỹ đạo. Không suy ra bất khả thi vật lý hay quan hệ nhân quả. Không thấy lỗi làm vô hiệu đánh giá trong kiểm tra này. GO giới hạn theo protocol.md, phụ thuộc khóa trước suy luận.

Cột cận là cận lựa chọn và cận tốt nhất, thiếu tính theo cận tốt nhất. Khe trước và khe nhỏ nhất trong bước đều tính bằng mm. Chỉ số lựa chọn bắt đầu tại 0. Mỗi bước 0,10 s. Dấu — là không có bước phục hồi cận trước kết thúc. Toàn bộ obs81, băm và phương án ghi trong forensic.json theo id và tick.

| ID | tick | giây | pha | issued trước | đề xuất chuẩn hóa | chọn/tổng | cận chọn | tốt nhất | thiếu | trước | min | phục hồi |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 00_00_ref | 1330 | 13.30 | approach | -0.02215, 0.01162, 0.00000 | -0.15562, -0.07369, 0.00000 | 10/11 | 99.420 | 99.470 | 0.530 | 105.321 | 104.898 | — |
| 00_00_ref | 1340 | 13.40 | approach | 0.00000, 0.00000, 0.00000 | -0.12472, -0.09816, 0.00000 | 10/11 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1350 | 13.50 | approach | 0.00000, 0.00000, 0.00000 | -0.12311, -0.10044, 0.00000 | 10/11 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1360 | 13.60 | stop | 0.00000, 0.00000, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1370 | 13.70 | latched | 0.00000, 0.00000, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1380 | 13.80 | latched | 0.00000, 0.00000, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1390 | 13.90 | latched | 0.00000, 0.00000, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1400 | 14.00 | latched | 0.00000, 0.00000, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 00_00_ref | 1410 | 14.10 | latched | 0.00000, 0.00000, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.209 | 99.209 | 0.791 | 104.898 | 104.898 | — |
| 06_00_ref | 1320 | 13.20 | stop | -0.03911, 0.00382, 0.00000 | 0.00000, 0.00000, 0.00000 | 0/1 | 99.115 | 99.115 | 0.885 | 106.485 | 105.572 | 1330 |
| 06_00_yaw | 1310 | 13.10 | approach | -0.03924, -0.00192, 0.00000 | -0.35401, 0.03495, 0.00000 | 10/11 | 99.330 | 99.923 | 0.077 | 107.113 | 106.171 | 1320 |

### 4.2. Đăng ký trước và tính mới

Từ 103 nguồn có bản ghi trong kiểm kê, gồm 96 nguồn đến C40, kế hoạch C41, C43-R2, C44 và reset của ba đợt này cùng C45-R1, lập được 406 tổ hợp pose, đích và hộp khác nhau. Kiểm tra chuỗi huấn luyện được ghi tại C02-R1, C24-R1, C30, C34. Phạm vi không chứng minh chưa từng có trong dữ liệu huấn luyện ngoài kiểm kê. Quy tắc ở protocol.md, danh tính, seed, băm 300 bộ nhiễu, đường chứng nhận và lịch chạy ở plan.json. Nhóm theo thứ tự, 10 cấu hình mỗi nhóm, dấu xen kẽ phía trên/dưới. Kiểm tra validate R1, khe nhỏ nhất trên các chứng chỉ đi đúng tới đích là 136,742 mm. Đây là tồn tại đường hình học, chưa chứng minh bộ điều khiển đi được. Không sàng lọc theo đầu ra.

| Nhóm | Biến thay đổi | Trùng pose đầu | Trùng đích | Trùng hộp | Trùng hình học | Trùng key và seed | Trùng đầy đủ |
|---|---|---|---|---|---|---|---|
| G1 | Hai đầu và yaw | 0 | 5 | 10 | 0 | 10 | 0 |
| G2 | Vị trí hộp | 10 | 10 | 0 | 0 | 10 | 0 |
| G3 | Nhiễu | 10 | 10 | 10 | 10 | 0 | 0 |
| G4 | Kết hợp, hộp gần đích | 0 | 6 | 0 | 0 | 0 | 0 |

### 4.3. Kết quả theo nhóm

Khe và sai số tính bằng mm, thời gian tính bằng giây. Tất cả 40 lượt vào zone, qua hộp, không quay lại, không va chạm, OOB, STUCK, horizon hoặc cutoff. Không có tick vi phạm khe, thời lượng 0 ms, không có mốc vi phạm đầu tiên. Clean-zone chỉ áp dụng khi sau lúc cả thân qua hộp còn đủ 250 mm theo x tới đích. G4 không đủ, không đưa vào mẫu số.

| Nhóm | Chính | Bổ sung | Cuối ≤50 | Zero ≥1 s | Clean-zone | Khe min | Lỗi max | Giữ ngắn nhất | Can thiệp | Chặn |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G1 | 10/10 | 10/10 | 10/10 | 5/10 | 10/10 | G1_08 142.789 | G1_06 30.552 | G1_03 1.01 | 0 | 0 |
| G2 | 10/10 | 10/10 | 10/10 | 4/10 | 10/10 | G2_06 162.869 | G2_02 12.701 | G2_00 1.00 | 0 | 0 |
| G3 | 10/10 | 10/10 | 10/10 | 3/10 | 10/10 | G3_08 175.630 | G3_04 19.409 | G3_03 1.00 | 0 | 0 |
| G4 | 10/10 | 10/10 | 10/10 | 5/10 | N/A | G4_04 108.503 | G4_00 15.574 | G4_02 1.00 | 21 | 0 |
| all | 40/40 | 40/40 | 40/40 | 17/40 | 30/30 | G4_04 108.503 | G1_06 30.552 | G2_00 1.00 | 21 | 0 |

### 4.4. Từng lượt theo thứ tự

Tất cả kết thúc goal và đạt cả hai cổng. Không có trường hợp thất bại. Cột 150 là số mẫu liên tục dài nhất đủ điều kiện chính. Cột 50 ghi tick đầu–cuối của chuỗi dài nhất đạt bổ sung. Giữ và zero là khoảng giữa mẫu đầu và cuối, không cộng thêm 10 ms. Dịch chuyển là chiều dài đường proxy trong cửa sổ 50. Phanh tính từ đầu quyết định chốt tới issued zero lần đầu. Chi tiết tick, nhiễu và lệnh trong rows.json, audit_rows.json và audit_events.json.

| ID | Khe mm @tick | Cuối mm | 150 | 50 | Giữ s | Max 50 mm | Dịch mm | Zero s | Đường m | Tổng s | Phanh s/mm | Tick đổi lệnh |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H_G1_00 | 172.084 @503 | 16.936 | 110 | 1381–1490 | 1.09 | 16.936 | 0.650 | 1.03 | 2.009 | 14.9 | 0.37/32.569 | — |
| H_G1_01 | 324.738 @399 | 5.742 | 108 | 1123–1230 | 1.07 | 6.554 | 0.844 | 1.01 | 2.188 | 12.3 | 0.39/37.630 | — |
| H_G1_02 | 204.719 @491 | 14.501 | 103 | 1378–1480 | 1.02 | 14.501 | 0.764 | 0.96 | 2.013 | 14.8 | 0.34/28.070 | — |
| H_G1_03 | 292.480 @405 | 4.322 | 102 | 1129–1230 | 1.01 | 4.901 | 0.856 | 0.95 | 2.188 | 12.3 | 0.35/30.347 | — |
| H_G1_04 | 177.964 @512 | 15.170 | 102 | 1379–1480 | 1.01 | 15.170 | 0.778 | 0.95 | 2.017 | 14.8 | 0.35/29.859 | — |
| H_G1_05 | 311.446 @407 | 7.805 | 107 | 1114–1220 | 1.06 | 8.587 | 0.855 | 1.00 | 2.171 | 12.2 | 0.40/39.680 | — |
| H_G1_06 | 202.842 @510 | 30.552 | 110 | 1371–1480 | 1.09 | 30.552 | 0.687 | 1.03 | 2.013 | 14.8 | 0.37/32.813 | — |
| H_G1_07 | 269.539 @398 | 9.399 | 107 | 1124–1230 | 1.06 | 9.399 | 0.895 | 1.00 | 2.175 | 12.3 | 0.40/39.967 | — |
| H_G1_08 | 142.789 @497 | 15.576 | 102 | 1389–1490 | 1.01 | 15.576 | 0.806 | 0.95 | 2.024 | 14.9 | 0.35/30.039 | — |
| H_G1_09 | 291.645 @351 | 1.725 | 104 | 1097–1200 | 1.03 | 1.725 | 0.835 | 0.97 | 2.143 | 12.0 | 0.33/26.845 | — |
| H_G2_00 | 199.326 @391 | 10.822 | 101 | 1390–1490 | 1.00 | 10.822 | 0.715 | 0.94 | 2.015 | 14.9 | 0.36/31.208 | — |
| H_G2_01 | 303.040 @319 | 5.777 | 108 | 1123–1230 | 1.07 | 5.777 | 0.862 | 1.01 | 2.172 | 12.3 | 0.39/37.761 | — |
| H_G2_02 | 183.915 @956 | 12.701 | 102 | 1349–1450 | 1.01 | 12.701 | 0.728 | 0.95 | 1.981 | 14.5 | 0.35/29.546 | — |
| H_G2_03 | 403.103 @793 | 6.083 | 107 | 1174–1280 | 1.06 | 6.894 | 0.842 | 1.00 | 2.254 | 12.8 | 0.40/39.596 | — |
| H_G2_04 | 166.185 @351 | 2.103 | 101 | 1400–1500 | 1.00 | 2.103 | 0.791 | 0.94 | 2.005 | 15.0 | 0.36/31.700 | — |
| H_G2_05 | 305.860 @337 | 11.662 | 104 | 1177–1280 | 1.03 | 12.427 | 0.888 | 0.97 | 2.151 | 12.8 | 0.33/27.229 | — |
| H_G2_06 | 162.869 @1011 | 11.748 | 102 | 1329–1430 | 1.01 | 11.748 | 0.823 | 0.95 | 1.981 | 14.3 | 0.35/30.141 | — |
| H_G2_07 | 374.395 @829 | 6.985 | 108 | 1163–1270 | 1.07 | 6.985 | 0.843 | 1.01 | 2.225 | 12.7 | 0.39/37.662 | — |
| H_G2_08 | 166.309 @297 | 2.037 | 101 | 1410–1510 | 1.00 | 2.691 | 0.721 | 0.94 | 2.017 | 15.1 | 0.36/31.249 | — |
| H_G2_09 | 266.984 @252 | 9.180 | 109 | 1192–1300 | 1.08 | 9.918 | 0.740 | 1.02 | 2.086 | 13.0 | 0.28/19.100 | — |
| H_G3_00 | 205.938 @510 | 10.071 | 107 | 1374–1480 | 1.06 | 10.071 | 0.897 | 1.00 | 1.994 | 14.8 | 0.40/39.982 | — |
| H_G3_01 | 375.771 @602 | 2.533 | 103 | 1158–1260 | 1.02 | 2.891 | 0.638 | 0.96 | 2.236 | 12.6 | 0.34/27.309 | — |
| H_G3_02 | 213.204 @505 | 3.841 | 102 | 1379–1480 | 1.01 | 3.841 | 0.650 | 0.95 | 2.002 | 14.8 | 0.35/29.057 | — |
| H_G3_03 | 372.714 @603 | 5.487 | 101 | 1160–1260 | 1.00 | 5.487 | 0.725 | 0.94 | 2.235 | 12.6 | 0.36/31.278 | — |
| H_G3_04 | 202.119 @521 | 19.409 | 103 | 1378–1480 | 1.02 | 19.409 | 0.890 | 0.96 | 2.001 | 14.8 | 0.34/28.840 | — |
| H_G3_05 | 376.856 @620 | 13.698 | 101 | 1160–1260 | 1.00 | 13.698 | 0.890 | 0.94 | 2.245 | 12.6 | 0.36/32.351 | — |
| H_G3_06 | 211.716 @518 | 2.182 | 107 | 1374–1480 | 1.06 | 2.977 | 0.896 | 1.00 | 1.997 | 14.8 | 0.40/39.971 | — |
| H_G3_07 | 379.499 @617 | 9.337 | 103 | 1158–1260 | 1.02 | 9.889 | 0.848 | 0.96 | 2.237 | 12.6 | 0.34/28.586 | — |
| H_G3_08 | 175.630 @490 | 14.521 | 107 | 1374–1480 | 1.06 | 14.521 | 0.896 | 1.00 | 1.981 | 14.8 | 0.40/39.974 | — |
| H_G3_09 | 384.071 @608 | 11.467 | 102 | 1179–1280 | 1.01 | 11.978 | 0.789 | 0.95 | 2.254 | 12.8 | 0.35/29.933 | — |
| H_G4_00 | 109.071 @1121 | 15.574 | 105 | 1286–1390 | 1.04 | 15.574 | 0.797 | 0.98 | 1.957 | 13.9 | 0.22/11.920 | 1100, 1110, 1120, 1140, 1160, 1190 |
| H_G4_01 | 147.170 @1299 | 2.931 | 108 | 1293–1400 | 1.07 | 3.288 | 0.781 | 1.01 | 2.261 | 14.0 | 0.39/37.231 | — |
| H_G4_02 | 108.638 @1188 | 12.353 | 101 | 1280–1380 | 1.00 | 12.353 | 0.688 | 0.94 | 1.951 | 13.8 | 0.26/16.143 | 1110, 1120, 1140, 1160, 1170, 1180, 1190 |
| H_G4_03 | 142.835 @1310 | 3.713 | 107 | 1304–1410 | 1.06 | 4.480 | 0.769 | 1.00 | 2.260 | 14.1 | 0.40/39.089 | — |
| H_G4_04 | 108.503 @1195 | 10.383 | 102 | 1269–1370 | 1.01 | 10.383 | 0.747 | 0.95 | 1.952 | 13.7 | 0.25/15.115 | 1110, 1120, 1130, 1150 |
| H_G4_05 | 149.604 @1315 | 9.506 | 102 | 1309–1410 | 1.01 | 10.024 | 0.744 | 0.95 | 2.264 | 14.1 | 0.35/29.657 | — |
| H_G4_06 | 109.213 @1188 | 5.138 | 107 | 1264–1370 | 1.06 | 5.138 | 0.895 | 1.00 | 1.951 | 13.7 | 0.30/22.622 | 1120, 1150 |
| H_G4_07 | 149.321 @1320 | 11.757 | 107 | 1314–1420 | 1.06 | 12.303 | 0.641 | 1.00 | 2.256 | 14.2 | 0.40/38.168 | — |
| H_G4_08 | 108.947 @1164 | 10.202 | 110 | 1261–1370 | 1.09 | 10.202 | 0.678 | 1.03 | 1.954 | 13.7 | 0.27/17.330 | 1130, 1160 |
| H_G4_09 | 141.451 @1325 | 4.831 | 102 | 1319–1420 | 1.01 | 5.086 | 0.807 | 0.95 | 2.256 | 14.2 | 0.35/30.058 | — |

Giữ yêu cầu 101 mẫu 10 ms hợp lệ, d thật ≤150 hoặc ≤50 mm, issued XY ≤0,03 m/s và |wz| ≤0,05 rad/s. Giữ 50 kéo dài 1,00–1,09 s. G2_00, G2_04, G2_08, G3_03, G3_05 và G4_02 vừa đúng 101 mẫu. Sai số cuối 1,725–30,552 mm. Zero tuyệt đối 0,94–1,03 s. Dịch chuyển trong cửa sổ giữ 50 là 0,638–0,897 mm, trong cửa sổ zero là 0 mm theo proxy. Không chứng minh đứng yên vật lý. Sau chốt vẫn có quãng phanh 11,920–39,982 mm trong 0,22–0,40 s. Không kéo dài episode. Giữ nguyên thứ tự va chạm, goal, OOB, stuck, horizon và commit cuối bước gốc.

Guard có 4.941 pass, 531 latch và 21 divert trên 5 lượt G4. Không có blocked hay fallback, không có thiếu hụt cận tốt nhất. Cận chọn thấp nhất 100,042751 mm ở G4_02, chỉ dư 0,042751 mm. Không đồng nhất với khe thực thấp nhất 108,503170 mm ở G4_04. Sai khác lớn nhất giữa cận tính lại và bản ghi 5,56×10⁻¹⁷ m. Không có cặp so sánh mới với B. Khác phân bố so với 16 điều kiện C45-R1, không suy ra giảm tần suất chặn nhờ thay đổi ứng viên.

### 4.5. Phương pháp và tài nguyên

Lệnh trong thư mục mã cô lập sau khi đặt biến đường dẫn theo env.sh. Các lệnh dưới đây là dấu vết, không có quyền chạy lại.

~~~text
python3 -B pins.py before
$X/.venv/bin/python -B forensic.py
$X/.venv/bin/python -B design.py
$X/.venv/bin/python -I -B smoke.py
$X/.venv/bin/python -I -B check.py
$X/.venv/bin/python -I -B seal.py freeze
$X/.venv/bin/python -I -B once.py 86db2f2bf48e80f75cf6db383b2e42736689a20392c5bf68639950c6a97be927
python3 -B score.py
$X/.venv/bin/python -I -B seal.py post
$X/.venv/bin/python -I -B audit.py 86db2f2bf48e80f75cf6db383b2e42736689a20392c5bf68639950c6a97be927 0dd602d61b19c7dc1c57e6f6b2d0e0b2d07011677ed8fd424f671c7e71393816
python3 -B pins.py after
~~~

Smoke dùng đầu ra ảo dừng ở checkpoint đúng đường dẫn và băm, 0 tick và 0 suy luận. Kiểm thử tính tay cho phanh, 100/101 mẫu, ngắt cửa sổ, thứ tự terminal và hình học trong prelock.json. Một lần tính lại độc lập từ raw, không import proxy, evaluator, policy hay checkpoint vào oracle, không replay. Đã kiểm tra luồng nhiễu, scan, chuỗi obs, pose, limiter từng tick, cận và quyết định, cửa sổ, terminal và các cổng. Không có vòng sửa.

5.493/12.000 quyết định, 54.930/120.000 tick, 40/40 lượt, CPU 12, một luồng tính. Đầu phiên df 3.569 MiB trống và 5.643.683 inode. Tại thời điểm lập báo cáo 772.6/3600 s, 720 mẫu định kỳ, mẫu đầu giây 46.001, khoảng lớn nhất 1.017 s. RSS cây cao nhất lấy mẫu 1003.92 MiB. Ước lượng ghi bảo thủ 30.79/96 MiB. Dung lượng trống thấp nhất 3553.74 MiB, 5643605 inode. Tính theo giá trị lớn hơn giữa dung lượng biểu kiến và cấp phát, cộng bộ đếm ghi worker lớn hơn, log và 4 MiB dự phòng. Có thể tính trùng. Có theo dõi cuối mỗi lượt và kiểm tra giữa lượt. resources.json ghi mốc cuối. Có khoảng trống trước mẫu đầu và sau mẫu cuối, không biết đỉnh tức thời và mọi ghi hạ tầng ngoài cây.

## 5. Những gì không thực hiện

Không pilot, chạy lại, thêm lượt, sửa thuật toán, huấn luyện, chạy đối chứng, thay trọng số, tác động trực tiếp hay đổi authority. Không build dự án, ROS, Gazebo, Nav2, HIL, robot, chỉnh repo, thay bằng chứng cũ hoặc thu hồi dữ liệu. Không stage, commit, push, tạo job tiếp theo hoặc cấp quyền runtime.

## 6. Giới hạn và khuyến nghị

Kết quả đủ để cân nhắc **review thiết kế tích hợp Gazebo ngoại tuyến**. Không đề nghị chuyển sang chạy. Ưu tiên xem xét khả thi đệ quy của guard và biên dự báo khi thay đổi góc quét, tiếp đó là độ bền của cửa sổ giữ sát ngưỡng. Chưa có căn cứ buộc huấn luyện thêm hoặc sửa guard từ 40 lượt này. Một quyết định sửa cần phân tích riêng. Chỉ có họ cảnh cũ, phòng ±4 m, đĩa 0,23 m, một hộp song song trục và nhiễu R1. Không kết luận tổng quát, hơn DWB hay an toàn vật lý.

Giữ nguyên lịch sử được báo cáo. C45 và C44 gốc INCONCLUSIVE, C44-R1 và C45-R1 hỗ trợ trong mẫu chẩn đoán, C43-R2 có kết quả kiểm soát yếu tố, C42 một phần, C41 có hạn chế stress, C40 toàn cục INCONCLUSIVE dù metric R2 PASS. R1 được chấp nhận một phần, còn hai sai khác LiDAR 8 m, yaw rất nhỏ, T11 NOT_RUN, C35 và C35-R1 INCONCLUSIVE, giới hạn đuôi C37 và khoảng trống provenance. Không thay đổi bất kỳ phán quyết cũ nào.

## 7. Git

Detached HEAD `e9e1cc0244e0026d36d6957ee98b175b567da573`, tree `7d57d30f04de0df205b4934d970f1679a0ece19e`. Git status sạch trước và sau, git diff --check, git diff --cached --check và --quiet đều không báo thay đổi. Không có commit mới.

## 8. Evidence và PLAN_UPDATE_PROPOSAL

PPO-C2-46 · IMPLEMENTED_OFFLINE_ONLY · SUPPORTED_IN_THIS_PROSPECTIVE_SAMPLE · PRODUCTION_RUNTIME_NOT_APPROVED. Branch tách rời, base và commit hiện hành `e9e1cc0244e0026d36d6957ee98b175b567da573`, không có SHA mới. Đã đáp ứng phụ thuộc pin C45-R1, kiểm tra 11 sự kiện, khóa 40 cấu hình, kiểm toán một lần. Blocker còn lại là giới hạn mô hình, provenance và thiếu phê duyệt bước sau. Chỉ đề xuất chủ sở hữu xem xét thiết kế ngoại tuyến. Không sửa plan hoặc ledger.

