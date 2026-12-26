Kết luận — B ở liên tục trong vùng đích cả 80 lượt, nhưng không có chuỗi lệnh tịnh tiến đủ chậm dài hơn 0,11 s. Target đã hiếm khi đủ chậm trước limiter.  
Tiến độ — PPO-C2-36 phân tích 160 episode R2 đóng băng. Không có thử nghiệm hành vi mới. Bản này chốt trước audit.  
Tôi cần quyết gì — Xét riêng một rà soát khả năng nhận biết lúc nên dừng từ tín hiệu sẵn có, giữ nguyên B và quy tắc dừng C2-16.

## Mục tiêu

Phân biệt đến đích, đi qua vật cản sạch và giữ đích. Chỉ kiểm tra tĩnh dữ liệu proxy ngoại tuyến ngày 23/12/2026. Architecture, AGENTS và governance hiện hành giữ nguyên. Phân tích riêng R1 theo phạm vi đã được chấp thuận một phần.

## Đã chứng minh

**Mẫu và đường đi.** Theo thứ tự config, 16 key gồm 8 I, 8 O, mỗi key có empty, C1 top/bottom, easy top/bottom, cùng seed nhiễu 3516 cho các cặp. A 19.146 và B 18.016 action. Tổng 37.162 action, 371.620 tick, 160 reset và terminal lịch sử. Đối chiếu thứ tự events, SHA nối observation, trường action, XY, khoảng hở từng đoạn, tổng quãng đường, mốc vượt, tiến thêm, quay lại, vào vùng, lý do dừng. Không va chạm, OOB, horizon, cutoff. Tiền tố C2-35-R1 1.610 dòng trùng byte (7 bắt đầu, 6 trọn vẹn, 218 action lượt dở), loại khỏi mẫu. C2-35 STOPPED_GEOMETRY và C2-35-R1 STOPPED_TIME_PROJECTION vẫn INCONCLUSIVE.

A và B đều vào vùng 80/80. Vượt sạch rồi vào vùng đạt A 36/64, B 64/64. R1 xét vượt hẳn cạnh sau cộng 0,23 m, sau đó tiến thêm ≥0,25 m theo x và giảm khoảng cách ≥0,25 m từ mốc vượt, không trở lại, gap toàn đường ≥0,10 m, không sự cố. B đạt 4/4 nhóm, cả hai phía trên cùng key đều 8/8, chênh số key hai phía với A lần lượt +8,+8,+7,+5 theo I C1, I easy, O C1, O easy. B có gap nhỏ nhất 179,134795 mm. Cả 32 cặp top của B đều giảm gap (trung bình −146,38 mm), vào vùng chậm hơn (trung bình +1,541 s) và giảm tỷ lệ mẫu đạt giữ. Bottom tăng gap và vào sớm hơn 32/32.

**Hai đồng hồ.** Mỗi tick 0,01 s, d≤0,15 m, chuẩn XY issued≤0,03 m/s, |issued wz|≤0,05 rad/s, khỏe, không contact. Nhật ký diag ghi đổi trạng thái. N mẫu liên tiếp dài N−1 khoảng, cần 101 mẫu, ghi nhận goal ở cuối action chứa mốc đạt nếu không va chạm. STUCK yêu cầu 101 vị trí và khoảng cách gồm cả mốc đầu cửa sổ, cách 10 tick, trong 10 s. Tiến bộ d đầu trừ d cuối <0,10 m và mọi cặp vị trí cách nhau <0,10 m. Thứ tự collision, goal, OOB, stuck, horizon 12.000 tick. Trần ngoài 300 action là 30 s. Không dùng yaw, tốc độ hay tổng đường đi để tính STUCK.

A goal 1, STUCK 79. B goal 0, STUCK 80. 159 lần STUCK đều đúng lần đầu thỏa theo dấu vết. Cửa sổ liền trước đã có tiến bộ dưới ngưỡng nhưng đường kính còn ≥100 mm. Ở B, đường kính cuối 84,91–99,79 mm, tiến bộ 26,03–67,49 mm, trong khi đường đi trung bình 10 s cuối 844 mm. STUCK phản ánh chuyển động bị giới hạn trong vùng nhỏ, không yêu cầu đứng yên. Không có bằng chứng trần 300 action cắt mất cơ hội. Không biết điều xảy ra sau terminal.

**Theo episode.** Mọi lượt chỉ vào một lần, không ra lại. Do đó thời lượng từ lúc vào đến cuối bằng cả tổng và chuỗi ở vùng dài nhất. A trung vị 10,605 s [1,10–10,77], còn 0,30–8,00 s tới trần lúc kết thúc. B 10,73 s [10,44–11,17], trung bình 10,759875 s, còn 6,00–9,20 s. B cách đích cuối trung bình 17,908 mm, trung bình các trung bình từ lúc vào 27,296 mm, vẫn đi thêm trung bình 949 mm. Khoảng cách cuối không phải trung bình trong vùng.

| Mẫu trong vùng | A | B |
|---|---:|---:|
| Mẫu kể cả hai đầu | 84.037 | 86.159 |
| Đạt đồng thời | 2.117 | 721 |
| Chỉ nhanh | 13.910 | 13.524 |
| Chỉ quay | 2.252 | 3.348 |
| Cả hai vi phạm | 65.758 | 68.566 |
| Tỷ lệ đạt gộp | 2,519% | 0,837% |
| Trung bình tỷ lệ từng episode | 3,591% | 0,832% |
| Có ít nhất một mẫu | 67/80 | 44/80 |
| Số mẫu đạt trung vị [min–max] | 22,5 [0–110] | 1,5 [0–52] |
| Số chuỗi trung vị [min–max] | 4,5 [0–16] | 1 [0–9] |
| Chuỗi dài nhất mỗi lượt, trung vị [min–max] giây | 0,06 [0–1,09] | 0,005 [0–0,11] |

Trung vị có thể nằm giữa hai mức tick. B 36 lượt không có mẫu nào và 4 chỉ có chuỗi đơn mẫu. A tương ứng 13 và 5. Vi phạm đồng thời chiếm nhiều nhất ở B 80/80, A 79/80. Tính chồng, nhanh và quay ở B 95,277% và 83,467%, A 94,801% và 80,929%. Nhanh nhiều hơn quay ở cả 160 lượt. Không lần nào đứt do xa, lỗi hoặc contact được ghi. Health là mặc định của proxy.

A có 385 chuỗi, 381 đứt (205 nhanh riêng, 146 quay riêng, 30 cả hai, tính chồng 235/176), 4 mở đến terminal gồm 1 goal. B có 140 chuỗi, 140 đứt (84/48/8, tính chồng 92/56). Trung vị thời lượng chuỗi ở cả hai là 0,04 s. Đặc biệt, xét từng điều kiện riêng, B có 7/80 lượt đạt 101 mẫu liên tiếp về quay, 0/80 về tịnh tiến, tối đa 12 mẫu tịnh tiến. A trừ lượt goal cũng tối đa 12 mẫu tịnh tiến. Đây là giới hạn trực tiếp trên dấu vết, chưa phải dự đoán nếu đổi điều khiển.

| Cảnh | A có mẫu /16 | B có mẫu /16 | B đạt / tổng tick | Dài nhất B (s) |
|---|---:|---:|---:|---:|
| Empty | 14 | 12 | 213/16.797 | 0,09 |
| C1 top | 16 | 3 | 12/17.163 | 0,07 |
| C1 bottom | 10 | 15 | 272/17.557 | 0,11 |
| Easy top | 16 | 3 | 16/17.094 | 0,06 |
| Easy bottom | 11 | 11 | 208/17.548 | 0,11 |

Theo I/O, A có mẫu 31 và 36/40, B 20 và 24/40. Dài nhất của B so A tốt hơn 27, kém 47, bằng 6 trên 80 cặp. Tick nối tiếp, cảnh cùng key và nhiễu ghép cặp phụ thuộc nhau.

**Target và limiter.** Với action có điểm cuối trong vùng, A 8.442, B 8.653. Cả hai ngưỡng vận tốc cùng đạt ở target A 11, B 1, issued A 233, B 75, measured A 232, B 70. Không clip trong tập này. Target B duy nhất đạt thuộc v35_i1 C1_top, issued cuối action ấy không đạt. 11 target A đạt đều nằm trong lượt goal. 5 giây cuối giao vùng, B chỉ 1/4.000 target đạt, 48/4.000 issued đạt. Tại 140 lần đứt B, target của action chứa tick đứt luôn vượt ngưỡng tịnh tiến, 110 lần vượt cả quay.

Theo trung bình đều episode, chuẩn XY target/issued/measured A 0,1316/0,0950/0,0950 m/s, B 0,1212/0,0907/0,0908. Trị tuyệt đối yaw rate A 0,2003/0,1245/0,1245 rad/s, B 0,2430/0,1923/0,1923. Sai khác cuối action trên ít nhất một trục A 6.820/8.442 và B 6.971/8.653. Limiter giới hạn từng trục 0,5/0,5/1 mỗi giây. B chạm mức biến thiên tối đa từng trục 5.138/4.505/5.838 lần. Đảo dấu x/y/w target 1.546/1.895/1.574, issued 1.535/1.878/1.110 trên 8.573 cặp kề B. Sai số XY target với issued sau 0/1/2/3 bước trung bình đều 0,0544/0,0491/0,0805/0,1196 m/s, yaw 0,1264/0,1095/0,1347/0,1845 rad/s. Phù hợp giới hạn tốc độ thay đổi, chưa định danh độ trễ độc lập.

Phân tích bổ sung theo đầu action loại bước đi vào. B chỉ 1/8.573 target đạt. Trong 75 action khởi đầu hợp lệ, 0 có target đạt và chỉ 1 giữ qua trọn 0,1 s. Ở khoảng cách đầu ≤30, (30,75], (75,150] mm, chuẩn XY target trung bình 0,12085/0,12208/0,11898 m/s trên 6.515/1.491/567 action. Không thấy giảm tốc bền khi đến rất gần. Cả 5 cảnh đều thất bại nên không thể ước lượng độ chính xác dự báo thành công. A duy nhất có chuỗi target đạt dài, là chỉ dấu hậu nghiệm.

**v35_o4 C1_bottom.** A vượt 15,95 s, tiến đủ 20,02, vào 28,60 ở 149,80 mm khi issued 0,03020 m/s và −0,03674 rad/s. Từ 28,61 đến 29,70 có 110 mẫu, chạm 1 s tại 29,61. 11 target sau khi vào đều đủ chậm và trùng issued cuối từng action. Cuối còn 119,89 mm, 0,02692 m/s và −0,04082 rad/s, 0,30 s tới trần. A đi thêm 30,88 mm, goal hợp lệ dù còn chuyển động. 79 lượt A khác tối đa 0,10 s. Chưa có lặp độc lập.

B vượt 6,99 s, tiến đủ 8,47, vào 10,91 ở 149,82 mm. Tại 11,00 issued 0,12969 và −0,27232. Giữ 16,76–16,80 rồi đứt do quay 16,81. Giữ 17,31–17,37 rồi đứt do nhanh 17,38. Tại 16,80 target 0,11209 và −0,37569 nhưng issued 0,00570 và −0,04020. Tại 21,90 STUCK, d 5,465 mm, target 0,16478 và +0,06152, issued 0,05195 và −0,27572, còn 8,10 s. Ca trung vị dưới B theo (hold,id) là v35_o7 top easy, vào 12,89, STUCK 23,60, không có mẫu đạt, A dài nhất 0,09 s.

## Còn thiếu

Reward eval B cộng theo action cuối trong vùng rồi trung bình 80 lượt cho progress +0,277, time −1,082, clearance 0, smooth −0,429, terminal −3. Không quan sát advantage, cập nhật, biến thiên theo seed học, nguyên nhân từ reward hay exploration. R1 dùng d/10 giới hạn 1 và sin/cos theo estimate. Gần đích, sai số hướng hoặc estimate có thể quan trọng nhưng không xác định được từ SHA. R1 vẫn chấp thuận một phần, hai sai lệch phân loại LiDAR thô 8 m, cảnh báo tiny-yaw, T11 NOT_RUN. XY lưu float, diag dùng trạng thái gốc. Không có phép đo phanh thật, bằng chứng Gazebo, HIL hoặc so sánh DWB.

Theo báo cáo cũ, C2-03 đã thấy vi phạm vận tốc, C2-04-R2/05 không có goal và thiếu thưởng terminal dương trong train. C2-06/07 có hạn chế KL và 25/45 lần mất giữ vẫn advantage thô dương. C2-08 giảm LR cải thiện tối ưu nhưng M0. Các cặp đề xuất và thử nghiệm C2-09/10 R1-S, 11/12 R2-D, 13/14 R-TARGET-005 và 15/16 curriculum đều không đạt chuyển giao mong muốn. Giữ quyết định dừng PPO thuần C2-16. C2-32 kéo dài bottom giúp đến vùng, C2-33 tách khó khăn top/bottom, C2-34 B đạt điều hướng nhưng giữ 0/40. Các mẫu này không cộng với R2. Tái học giữ cần kiểm soát quên tránh vật cản và quyết định riêng mở lại hướng đã dừng. Đổi reward, LR hoặc action đơn lẻ chưa được dữ liệu biện minh.

## Bước kế tiếp

Chỉ đề nghị Owner xét một rà soát ngoại tuyến về tín hiệu kích hoạt dừng, không chạy controller. Giả thuyết có thể nhận biết cơ hội dừng từ khoảng cách quan sát ≤0,10 m mà không kích hoạt sớm. B cố định, A đối chiếu, 16 key × 5 cảnh cũ seed nhiễu 3516, không thêm seed train hay gộp seed 3216. Chỉ khi được phép riêng mới kiểm tra khả năng khôi phục reference từ measured đã ghi theo công thức estimate, đối chiếu SHA tail cho mọi mốc có SHA. Thiếu xác thực thì kết luận chưa xác định. Dùng XY thế giới riêng cho chấm hậu kiểm. Yêu cầu B 80/80 có lần đầu nhận biết trong vùng thật, sau advance ở cảnh vật cản, còn ≥1,5 s tới terminal cũ, 0 kích hoạt sớm. Sai một ca thì bác bỏ điều kiện này. Giới hạn 600 s, 12 MiB, một CPU, 37.162 hàng lịch sử, 0 action mới, 0 train và 0 thay đổi. Không suy diễn hành vi sau kích hoạt.

Nếu sau này cân nhắc bộ dừng ngoài PPO, đó là điều khiển lai cần duyệt kiến trúc riêng, giữ Nav2 Planner, không chạy FollowPath song song, giữ vy, SafetySupervisor và FinalTwistPublisher duy nhất. Hàng rào đề xuất cho mọi so sánh hành vi tương lai là giữ R2 4/4 (8 empty, 8 top, ≥6 cùng hai phía, 0 unsafe mỗi nhóm), zone 80/80, clean_zone 64/64, không va chạm/OOB, gap tối thiểu ≥ giá trị B gốc, không giảm gap từng cặp top. Yêu cầu goal thật 80/80 theo chuỗi issued 101 mẫu. Đây là đề xuất sàng lọc, chưa phê duyệt hay đạt được. Không tạo job.
