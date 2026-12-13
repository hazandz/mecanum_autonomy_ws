# B2.3 M1 — Final corrective, kết luận hiện hành

**INCOMPLETE — bàn giao vòng corrective cuối cho Workspace.** Production giữ nguyên tại `3e9486b8da94e3f2e0fd5329d785d6e2edb4f36f`. Mốc audit và source của lượt kiểm mới là `f05eca809dcdc4aafd9c1bd3f53d0c89ff95f83f`. Worktree duy nhất `/home/hazan/roadmap-b-b23-local-training-integration`, branch `roadmap-b-b23-local-training-integration`. Bốn đầu việc FINAL-01..04 được xử lý dưới đây, có giới hạn được chỉ rõ. Không tự đóng M1, B2.3 hoặc chuyển sang triển khai M2.

Replay đã gọi `policy_step`, BIND/ACK, admission, Safety, Final publisher, ingress, application và B1 qua ReceiptGate C++ thật trong fixture. Ma trận causal 270 có bảng v2 dự báo trước phiên, 30 commit và 240 alignment timeout trước BIND. Model được xây sau quan sát lịch cũ và kiểm thêm holdout, không gọi oracle độc lập lịch sử. Runtime 505/A/B/019 còn thiếu timestamp hoặc scheduler để xác định duy nhất nguyên nhân. Hai finding M2 cần thiết kế riêng là evidence sink lỗi có thể ngăn submit INHIBIT, và seam R08 chưa đối chiếu đủ UUID/key B1 giữa bốn sổ. Các dữ kiện này không phải runtime acceptance.

## Tiêu chí và kết quả corrective

| Tiêu chí | Bằng chứng hiện hành | Giới hạn / disposition |
|---|---|---|
| FINAL-01 nhánh R01a/R08/R09a | Bảng branch dưới đây; cùng input/state/schedule cho 6 policy call, route × holder on/off, facts ledger giống nhau | Chỉ phần giao nhau `policy_step`; reset W0/W1 và full oracle diagnostics chưa được chạy trong test mới |
| FINAL-02 timing/cause | Bảng nhãn source/fixture/runtime riêng; dùng lại plan v2 và raw cũ | Nguyên nhân runtime duy nhất UNKNOWN; không chạy ma trận mới |
| FINAL-03 đầu vào M2 | Bảng interfaces, lỗi sink/cleanup, ledger completeness/consistency/selection và thứ tự M2/M3 | Thiết kế đề xuất, không tự phê duyệt hay sửa production |
| FINAL-04 tái tạo | Hướng dẫn thống nhất, 66 test focused mới đạt, metadata hash/log | Không cộng với 383 hay 91 trước vì test trùng; probe FAIL riêng giữ nguyên |
| Một lịch xuyên suốt | Normal và early bind qua gate C++/B1/four books đã có; cross-route hiện hành commit | Transport, service ACK, physics và observation0 vẫn mô phỏng |
| Clock chung | Shared steady trong policy fixture, ROS độc lập; các biến thể clock có log riêng | Queue writer và OS thread scheduling không phải đo realtime |
| A–G | Bảng lịch sử và mục tổng hợp A–G giữ nguyên phía sau | D cho lỗi evidence có cleanup không đạt là kết quả phải giữ, không đổi verdict |
| 270 lịch | Plan v2 SHA `bba31a1cd72e23f861f60af633b55fb808447df487fac49e3a726a075a05519e`; 270 dòng duy nhất | 30 COMMIT, 240 alignment TimeoutError theo scheduler; fixture assumptions, không tỉ lệ runtime |
| Production/Git | Lượt này chỉ sửa test/report; giữ AGENTS/build/install/log Owner | Push FF sau Audit, remote readback cần ghi checkpoint |

## Đối chứng A–G hiện hành và phân loại finding

| Đối chứng | Kết quả đã kiểm | Lỗi / cleanup và giới hạn |
|---|---|---|
| A thiếu application | Gate C++ Applied, status fixture bỏ application; không B1 | Timeout missing facts/freshness; fake INHIBIT và gate Invalidate, không chứng minh mất DDS |
| B ACK muộn sau hủy | Hủy sau bind, fake INHIBIT trước future APPLIED; không POLICY/B1 | Ingress giữ inhibited, pending ACK rỗng; gate faulted/empty có thể pending=true, RPC model |
| C zero thay | Tick chen trước fence làm retry trước BIND | Retry sau đó có thể bind rồi timeout freshness, không gán timeout cho stale đầu; cleanup fixture |
| D writer chậm/đầy/lỗi | 0/5/25/100ms với producer tiếp tục vẫn commit cùng key trong fixture | Full/error không B1 nhưng INHIBIT không submit và gate queue còn dữ liệu; cleanup không đạt trong fixture |
| E trễ một tick | ACK/admission/native receipt theo các lịch riêng qua gate/full selection | Callback receipt Python trễ không B1; ACK/physics/transport và cleanup vẫn model |
| F sai identity/token/sequence | C++ gate từ chối mutation config/session/lifecycle/publisher/source/UUID/token/sequence; duplicate đúng được phân loại | Giữ fault đầu và không commit khi sai; không phải plugin/DDS |
| G ledger sai | Checker test-only bác UUID/key/CDR/missing, selection từ full stream bắt key cũ | Seam soak synthetic vẫn nhận B1 UUID/key swapped; không tự xem checker mới là acceptance verifier |

| Loại | Finding cụ thể | Mức chứng minh / việc tiếp |
|---|---|---|
| Production issue | Emit CONTROL_REQUEST trước submit có thể ngăn INHIBIT khi sink lỗi | PROVEN_BY_SOURCE và PROVEN_IN_OFFLINE_FIXTURE tại session/stop; trạng thái backend plugin thật UNKNOWN; đầu vào M2 |
| Production issue | Seam _run_b2_soak trả outcome với UUID/key B1 sai trong synthetic ledger | PROVEN_IN_OFFLINE_FIXTURE và audit downstream source; verifier ngoài runner UNKNOWN; đầu vào M2 |
| Fixture limitation | Observation0 dựng sẵn; W0/W1/reset reuse chưa chạy cross-case | Chưa thực hiện trong bounded corrective này, không phải thiếu quyền offline; không tuyên bố reset equivalence |
| Fixture limitation | RPC/physics/transport, callback ordering và fake process/context cleanup | Các kết quả model có điều kiện; không runtime acceptance |
| Evidence limitation | Bốn POLICY ledger không chứa đủ SAFE_STOP adjacent và toàn receive stream | Cần full Final CDR, ingress received time, evaluation clocks và binding/barrier |
| Evidence limitation | Runtime thiếu ready/take/lock holder/scheduler cùng identity và queue insertion marker | UNKNOWN; không suy native receive từ file writer hoặc thêm field mới trước thiết kế |

## FINAL-01 — Audit các đường chạy

Các đường `runner` dưới đây là `ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py` tại production baseline và `f05eca8` (bytes production giống nhau). `ingress` là `runtime_simulation/local_training_ingress.py`. Tất cả vị trí là line source, không phải line artifact.

| File / dòng | Điều kiện | Thay đổi hành vi | Quyết định hay quan sát | Ca / evidence |
|---|---|---|---|---|
| runner 16399–16400 | packet.case R01a | `_r01a_smoke`, `_r01a_reset_pair_window_enabled` | Chọn đường scheduling/snapshot | R01a; PROVEN_BY_SOURCE; cross-case bật đúng cả hai flag |
| runner 4713,7006–7030 | R01a và tập event cho phép | Evidence qua sink trực tiếp tránh emit lock, một số event không thêm self.events | Quan sát nhưng failure/backpressure có thể tác động control | R01a vs khác; PROVEN_BY_SOURCE; test `_emit` hiện có, không proof equivalence mọi event |
| runner 7473–7482 | R01a standstill, đúng receipt object/TID, deferred dispatch | `on_receipt(...nonblocking=True)` để giữ FIFO khi lock bận | Scheduling/delivery | Reset/W1 R01a; source; cross-case step không tới callback executor này |
| runner 7487–7490 | R01a Safety callback thực | CDR snapshot ngoài hot lock | Snapshot/ingress | R01a; source; UNKNOWN executor path trong corrective |
| runner 10264 | R01a read native | bounded pread thay reader thường | Observation latency/watermark | W1/native; source, existing reader tests |
| runner 10425–10448 | R01a standstill receipt yield | Pause publication, track revision và equivalent lifecycle, yield | Admission fence W1 | R01a; source; reset fixture không chạy lại |
| runner 10546,10574 | R01a quiesce/callback | Yield và callback sau publication | Order/scheduling | W0/W1/step freeze; source + policy fixture intersection |
| runner 10814 | R01a cleanup | Bổ sung counter vào cleanup | Quan sát | R01a; source; stop lỗi sink đã có đối chứng |
| runner 11315–11354; ingress 1094–1105,1281–1304 | R01a reuse flag + token/window hợp lệ | Geometry cache; try snapshot; reuse committed pair bằng token bất biến, tối đa16 refs | Reset snapshot chọn mẫu | R01a reset; source, historical unit tests; corrective không full reset |
| runner 11420,11479,11503,11532 | R01a measurements/reset | Profile, yield batch2 thay1, recheck/snapshot reuse | Scheduling và chọn observation0 | R01a reset; source; UNKNOWN full W0→obs0 trong corrective |
| runner 12487–12501 | R01a early window + current output + direct native | Kiểm direct native ngay sau forced Safety tick với age/headroom | Chọn zero | Source; native early fixture, 20ms ±1ns qua closure |
| runner 13879 | R01a early-bind aborted latch | Callback APPLIED sau abort không mở admission | Quyết định | R01a; cancel/late ACK native fixture |
| runner 14123–14186 | R01a callback BIND | Check deadline; eager coroutine submit; check task errors; own tasks | Quyết định và scheduling | R01a early; same-input comparison chạy được |
| runner 14217,14250,14320,14394 | R01a early-bind tiếp nối | Theo dõi receipt/ACK tasks, recheck/cancel/fault trong handoff | Quyết định/delivery | R01a; same-input, superseded, cancel tests; không mọi ordering |
| runner 13842–146xx | Normal policy step, case packet đủ điều kiện | Chọn zero, fence producer, bind, ACK validation, token admission, receipt/application, cutoff/B1 | Control | Shared all cases; fixture gọi production, gate C++ thật |
| runner 16356–16383,17535,17643–17670 | oracle_lock_attribution/clock/GIL opt-in | Tạo probes, đổi timing/evidence route, export và validation exclusivity | Quan sát có chi phí và failure | Full diagnostics cần constructor rclpy Context/Node/SingleThreadedExecutor, subscriptions/DDS/executor thread tại6605–6898; không được launch trong lượt này nên UNKNOWN end-to-end |
| runner 6696,6810,6898,7547,7743,10997,11248 | lock attribution thực | Bracket lock/dispatch/wake, producer timing; giữ bounded/drop metadata | Quan sát/timing | Source; không giả chỉ bật flag; holder subprobe được chạy thật riêng |
| runner 10604–10829 | stop/close_context | Hold/inhibit, cancel/join, close context, emit cleanup | Control + evidence | Cả ba route; queue failure đối chứng giữ lỗi inhibit và snapshot gate |
| ingress bind_lifecycle354; join1107–1115 | lifecycle/backend/oracle | Identity/epoch/freshness và exact stamp/iteration; bind pending token | Control | Chung, source và native policy fixture; case fault injection đã có |

Các nhánh clock/GIL riêng và các thuộc tính `_r01a_smoke` được kiểm bằng tìm kiếm toàn source, không chỉ một callsite. Phần `training_child` chọn artifact/seeds/outcome khác nhau theo case; whole R09a contract yêu cầu B2_GOAL_SETTLE và R08 yêu cầu30 seeds, do đó không thể dùng ba scenario khác nhau để tuyên bố tương đương.

**Đối chứng cùng input.** `b23_m1_holder_probe_pair.py::test_final_cross_case_shared_policy_input` gọi cùng fixture với B2_SOAK_V1, action `(0,.4,0)`, cùng observation0, lifecycle, seed/state, clock và lịch service/physics. Thay duy nhất route R01a/R08/R09a (packet case thật của fixture, `_r01a_smoke` và ingress pair flag theo training_child), cùng `native_gate_probe_off/on`. Sáu call đều qua BIND/ACK/admission/gate/B1. Facts bốn ledger, bỏ raw CDR padding, giống nhau trong cả sáu; CDR được decode và kiểm các field mà chain dùng, không khẳng định mọi decoded field tương đương. Holder on tạo probe record thực, 0 drop/metadata_error; off không có probe report. Đây là giao nhau của policy_step hợp lệ với B2_SOAK, không phải whole R09a artifact/task equivalence. Không có W0/W1/reset lại trong test này.

Full `oracle_lock_attribution` không được giả bằng boolean. Nó được constructor cài probe và executor, dùng callback thật; vì thiếu ROS graph/backend service/clock/DDS producer và không có quyền launch ROS, corrective chỉ source-audit các nhánh đó. Dependency không thể giải bằng dựng một biến cùng tên. Đây là giới hạn FINAL-01 để Workspace quyết định chấp nhận offline.

## FINAL-02 — Timing và nguyên nhân

| Kết luận | Nhãn | Nguồn / giới hạn |
|---|---|---|
| Cửa sổ 25–35ms trước scan100ms; receipt lựa chọn phải đúng output, identity, tuổi và proof | PROVEN_BY_SOURCE | runner2681–2750,12164–125xx; reset freshness200ms và watchdog100ms giữ nguyên |
| ROS fixture bước10ms, Safety20ms, Final callback delay0/10/20ms, native0/10/20ms; cùng hạn xử lý theo quy ước rồi yield | PROVEN_IN_OFFLINE_FIXTURE | matrix causal scheduler, không lịch DDS; Safety−10/+10 tương đương modulo20 |
| Tập phase0,10..90 chỉ có stamp residue70 trong cửa sổ65–75; thêm10ms có thể đưa current thành80, ngoài cửa sổ | PROVEN_IN_OFFLINE_FIXTURE | arithmetic model + forced holdout; cần current-output không bị supersede, geometry chưa đủ |
| 240 lịch delay dương không tới callback/BIND và hết deadline alignment; 30 zero-delay commit đúng plan v2 | PROVEN_IN_OFFLINE_FIXTURE | fixed-plan v2 và full-selection270; model dựng sau quan sát, kiểm holdout; không xác suất runtime |
| Chỉ một physics tick có thể làm mất witness trước khi coroutine kiểm tiếp | PROVEN_IN_OFFLINE_FIXTURE | causal timeout trace seq12 ROS1.170→1.180; source không hứa executor sẽ chạy giữa hai bước |
| Current Safety output thay đúng lúc native receipt cũ tới làm một phase không có witness dù hình học còn cửa sổ | PROVEN_IN_OFFLINE_FIXTURE | edge-current phase15 snapshot, phase5/25 đối chứng; không suy mọi timeout |
| 505 reset1 hoàn tất rồi timeout POLICY alignment; A/B flags4;019 completed2reset1step ở SHA688bea4 và attribution bật | REPORTED_FROM_PRIOR_RUNTIME | packet/manifest/worker/evidence-audit.json đã có ở M1; không ghép run hoặc đổi SHA |
| Khóa emit/ingress, GIL/CPU/DDS/scheduler tạo trễ runtime duy nhất của 505/A/B | UNKNOWN | Thiếu timestamp actual take/ready/runtime lock owner/scheduler cùng mẫu; superseded counters chỉ khoanh vùng |
| Diagnostic bật đã làm019 thành công | HYPOTHESIS | Có khác cấu hình/đường evidence, một lần thành công không là đối chứng nhân quả same input/load |
| Writer chậm thuần và writer lỗi khác nhau | PROVEN_IN_OFFLINE_FIXTURE | Queue production chậm với producer tiếp tục vẫn commit 0/5/25/100, virtual hold0/20/30/100; lỗi/full chặn emit→INHIBIT submit |
| Producer delay có thể mất phase, khác queue writer chạy nền | PROVEN_BY_SOURCE | record vẫn deepcopy/acquire/put tại producer; emit_sync giữ lock có thể chặn; bounded queue không xóa chi phí producer |
| ROS đứng/steady tiến, steady đứng/ROS tiến, ROS lùi đã có negative fixture | PROVEN_IN_OFFLINE_FIXTURE | clock scenarios giữ first error, producer dừng theo thiết kế; chưa có model slow ROS liên tục/tải thật |
| ROS chậm liên tục với producer độc lập và diagnostic executor on/off | UNKNOWN | Chưa có test causal cho biến thể đó; không tự mở runtime trong corrective |

Không cộng khoảng lồng nhau. Timestamps backend receive, Enqueue, consume/application, status delivery và writer collected/file-write là các mốc khác. Native row causal sửa chỉ ghi sau gate Enqueue, không lấy writer arrival làm receive. Cần thêm runtime timestamp same identity cho enqueue/ready/take/selected producer/bind revision/application để phân biệt runtime chờ CPU, khóa hay I/O. Không dùng tỷ lệ30/270 dự báo runtime.

## FINAL-03 — Đầu vào thiết kế M2

### A. Backend confirmation bằng giao diện hiện có

| Nguồn hiện hành | Dữ liệu có | Dữ liệu thiếu / truy xuất |
|---|---|---|
| FinalIssuedCommandReceipt.msg:8–21 | lifecycle, step/UUID, source instance/seq, final publisher/seq, publish header ROS, command6axis | Không session/config/token/native receive/enqueue/application. Session/config lấy binding; full CDR ở final-events |
| SimulationContactState.msg:14–40 | session/config/backend, status seq, lifecycle, physics iteration, health/masks, fault/inhibit, applied valid/publisher/key/iteration/stamp | Không native receive/enqueue/gate disposition/token/binding revision. Applied evidence là một status, pending application được reset sau publish; cần giữ status CDR/history |
| LocalTrainingBackendControl.srv | request identity/seq/op, expected revision/backend, pending step/UUID/barrier; response QUEUED/APPLIED/reason/revision/iteration/stamp/token | ACK service không tự chứng minh POLICY receipt applied. Pin request/response CDR và times trong control logs |
| ReceiptGate C++ | Enqueue receive steady, ConsumeNext decision, exact key, admission token/bind time, watchdog, fault reason/watermark, Invalidate | Internal state chưa thành public message. Offline bridge đọc thật; runtime native logs cung cấp một phần, queue insertion marker riêng không có trên mọi đường; thời điểm insertion thực và sai số clock giữa log/transport là UNKNOWN khi thiếu record |
| native-events.jsonl | backend_system.cpp3981/4074 receive key/seq/stamp/steady,4327 admission,4386 gate result, application log/status | Stdout→file đọc lại trễ và flush có thể chặn; native timestamp không phải writer timestamp. Queue insertion exact và callback take/scheduling thường UNKNOWN |
| final-events.jsonl | Full FINAL_PUBLISHED CDR, publisher key, output/publish provenance | Không native receive/apply; stream completeness cần manifest và ingress đối chiếu |
| Worker ingress | receipt received steady/CDR, lifecycle bind/barrier, backend status/CDR/exact join, retained proof, application/cutoff/commit | Snapshot không giữ vô hạn; không thay native arrival bằng callback arrival. Native watermark/read offset là trạng thái quan sát |

Ưu tiên tái sử dụng receipt key + status application + control revision/token + full stream và index sau run. Chỉ cân thêm interface nếu chứng minh không truy xuất được binding/application authority bằng dữ liệu hiện có; thay public schema/topic cần Owner duyệt riêng. Chẩn đoán queue insertion có thể dùng native record nhỏ có identity/steady và bounded policy thay vì lập service mới.

### B. Evidence failure và cleanup

| Điểm lỗi | Hành vi source / kết quả | Hệ quả cần giữ |
|---|---|---|
| Trước request submit | coordinator212 emit CONTROL_REQUEST trước port.submit; queue156xx latch full/sink error | INHIBIT có thể không tới backend; source + native fixture xác nhận, không có ACK |
| Sau submit trước ACK | ControlSession giữ owned future, poll/callback với deadline; sink lỗi ở record khác có thể abort | Backend có thể đã nhận/apply; cancel client không hủy chắc native RPC; cần INHIBIT/reconcile |
| Sau ACK/on_applied | coordinator callback có thể đã arm token; revision được update trước emit ACK_OBSERVED319 | Emit lỗi không rollback backend; uncertain/fault bookkeeping cần bảo toàn, không replay mutation mù |
| Queue full | record put_nowait raise, latch _error, subsequent emit fail | Không giảm bằng chứng bắt buộc, không tính PASS, giữ lỗi đầu và cleanup error riêng |
| Writer exception | _sink_error, producer/close raise | close/WORKER_CLEANUP cuối có thể không ghi được, phải có fallback audit record ngoài sink lỗi |
| Timeout / ACK muộn / sai identity | validation fail, fault/uncertain, pending calls; abort latch chặn rearm sau hủy R01a | Late ACK giữ bằng chứng, đúng invocation/request/backend/schema; không giả ACK |
| stop/close_context | runner10604–10829 hold/inhibit/cancel/join/context và emit cleanup | Tests có fake context/worker join; không khẳng định process reaped từ stub |
| backend INHIBIT / gate Invalidate | backend2926..2933 đóng policy/emergency zero; gate433..444 fault+queue clear | Pending có thể còn, không phải quyền POLICY còn hiệu lực |

`Invalidate` không xóa `pending_policy_`; `SetExpectedPolicyStep` và `RecordPolicyAdmission` từ chối khi faulted, `ConsumeNext` giữ fault. ACR §5.8 yêu cầu INHIBIT/reset/fault hủy pending operations có thể mở admission (operation mutation/service queue), còn BIND_RESET_CONTEXT mới clear current/pending step. Điều đó khác việc field internal pending_policy_ phải false sau invalidate. Các đoạn đã rà không quy định clear record đó, trong khi faulted gate bác bind/admission. Vì vậy pending=true là record tồn tại của phiên faulted, không tự kết luận vi phạm Safety hay phiên còn mở. Nếu muốn invariant clear-pending mới cần contract decision; M1 không sửa semantics.

**M2 tối thiểu đề xuất.** Tách nghĩa vụ gửi/check ACK INHIBIT cleanup khỏi khả năng ghi vào sink đã lỗi, dành riêng closing operation, giữ exact pin/request/deadline/identity và lỗi evidence gốc. Ghi audit lỗi/ACK vào kênh nhỏ bền vững được duyệt, không chuyển run thành PASS khi mất evidence. Không bỏ validation, không mở POLICY, không retry mutation không idempotent bằng suy đoán. Trước chọn patch cần test fail trước submit, sau submit, sau ACK, queue full/sink exception, ACK timeout/late/wrong, double-error và cancellation; giữ zero/inhibit và gate state. Đây là đề xuất cần Workspace/Owner chốt, chưa triển khai.

### C. Kiểm bốn ledger sau chạy

| Thành phần | Giới hạn đã chứng minh |
|---|---|
| `_soak_ledger_counts`16021 | Đếm record và UUID duy nhất, không chứng minh tập ID bằng nhau |
| `_r08_motion_coverage`16032 | Join issue/final/applied + Physics cho motion, không đọc B1; CDR key là nguồn chính ở application |
| `_run_b2_soak`16282 | Count+motion, synthetic B1 UUID/key swapped vẫn trả outcome; downstream17588/18514/19087 checks exit/cleanup/binding/hash, chưa thấy join4 trong R08 |
| Verifier ngoài runner | UNKNOWN. Search local test/validator không tìm bước canonical khác được pin bởi campaign; Workspace có thể có independent audit bên ngoài repo |
| Checker M1 | Join consistency + reconstruction source selector khi có full Final/ingress; test-only, không verifier acceptance |

Thuật toán M2 đề xuất theo ba tầng. Completeness kiểm file/manifest/invocation, required run/reset/episode counts và record missing, không dùng số dòng Final thay issuance. Consistency dựng map bằng `(session,lifecycle,step,UUID)`, mapping final `(publisher,final_seq,source_instance,source_seq)`, decode CDR và so metadata, backend application exact key/iteration/stamp/config/backend, B1 cutoff/key/UUID; duplicate identical phân loại rõ, conflicting hoặc swapped reject với file/line/key đầu. Selection cần full FINAL_PUBLISHED bao gồm SAFE_STOP, ingress receive steady và evaluation ROS/steady, bind/reset barrier và đúng publisher context. Gọi core selector hoặc implementation hậu kiểm được audit để chọn greatest final sequence có stamp≤cutoff, adjacent sequence với cutoff<stamp≤evaluation; proof applied không sau cutoff, freshness hai clock. Bốn POLICY ledger riêng không chứng minh r_plus SAFE_STOP. Kiểm missing selected/adjacent, same stamp ordering, duplicate conflict, CDR field đổi, key cũ cùng UUID, application sau cutoff và rollback.

### D. Thứ tự M2/M3 đề xuất

1. Workspace chốt semantics evidence/closing cleanup và nguồn proof authoritative. Không cần đổi interface trước khi đánh giá log/status hiện có.
2. M2 sửa hẹp evidence failure→INHIBIT và bổ sung hậu kiểm ledger/selection, mỗi finding một regression đúng seam. Rollback bằng revert commit riêng; không trộn với đổi scheduler hoặc threshold.
3. M2 kiểm offline nguồn/binding rồi smoke mặc định trong quyền packet riêng; fault cases/cleanup liên quan sau gate smoke. Không dùng model30/240 làm acceptance runtime.
4. M3 chỉ nghiên cứu orchestration/reset-step transaction hoặc lockstep nếu Owner chọn thiết kế sau M2; public interface/pause semantics/cutoff/threshold changes cần phê duyệt. Rủi ro queue reorder, snapshot lifetime, delayed ACK rearm, evidence loss và status application transient phải có counterexample.

Thao tác nội bộ test fixture, index, serializer/log pure có thể làm trong phạm vi sau này nếu đã được giao; đổi contract/architecture/schema, runtime packet, training hoặc merge cần quyền tương ứng. Vòng corrective này dừng sau bàn giao, không tự thực thi các bước trên.

## FINAL-04 — Hướng dẫn offline thống nhất

Mọi lệnh chạy từ repo root. Dùng venv hiện có Python3.12 `/home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python`, ROS Jazzy interfaces2.8.0, pydantic2.10.6. Source origin được pin bằng PYTHONPATH repo; bridge build từ receipt_gate.cpp source và C ABI test. `_b23/m1` đã trong git/info/exclude, bytecode/cache/temp/log/JUnit chỉ ở đó.

```bash
source /opt/ros/jazzy/setup.bash
source _b23/m1/install/setup.bash
export PYTHONPATH="$PWD/ros2_ws/src/mecanum_nav_rl:$PWD/ros2_ws/src/mecanum_nav_bringup:$PYTHONPATH"
export PYTHONDONTWRITEBYTECODE=1
export TMPDIR="$PWD/_b23/m1/tmp"
mkdir -p "$TMPDIR"
export M1_GATE_LIBRARY="$PWD/_b23/m1/receipt-gate-identity-v2.so"
g++ -std=c++17 -O2 -shared -fPIC -I ros2_ws/src/mecanum_sim_backend/include \
  ros2_ws/src/mecanum_sim_backend/src/receipt_gate.cpp \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_receipt_gate_bridge.cpp -o "$M1_GATE_LIBRARY"
PY=/home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python
"$PY" -c 'import sys,pydantic,mecanum_nav_rl; from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt; print(sys.version,pydantic.__version__,mecanum_nav_rl.__file__,FinalIssuedCommandReceipt.__module__)'
# Plan v2; không đưa plan artifact vào Git.
"$PY" ros2_ws/src/mecanum_nav_rl/test/b23_m1_fixed_plan_probe.py --emit-plan _b23/m1/final-plan.json
sha256sum _b23/m1/final-plan.json
# Focused corrective gồm cross-route 6 calls + holder pair + gate + ledger/full selector.
"$PY" -m pytest -q -p no:cacheprovider \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_holder_probe_pair.py \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_native_gate_probe.py \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_four_ledger_checker_probe.py \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_full_stream_selection_probe.py \
  --basetemp=_b23/m1/final-corrective-focused --junitxml=_b23/m1/final-corrective-focused.xml
# 270 chỉ khi cần, không chạy lại trong corrective vì chỉ thêm route param fixture.
M1_BACKEND_SPLIT=1 M1_NATIVE_GATE=1 M1_PLAN_FILE="$PWD/_b23/m1/final-plan.json" \
  "$PY" -m pytest -q -p no:cacheprovider \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_fixed_plan_probe.py \
  --basetemp=_b23/m1/final-plan-rerun --junitxml=_b23/m1/final-plan-rerun.xml
```

Chọn basetemp mới khi tái chạy để bảo toàn log trước. Xác minh plan bằng SHA chuẩn v2 ở trên. `M1_BACKEND_SPLIT=1` chọn interleaving mô hình tách backend; `M1_NATIVE_GATE=1` gọi gate C++; `M1_GATE_LIBRARY` chọn ABI2. Trace opt-in `M1_TRACE_TIMEOUT`, `M1_TRACE_DIRECT`, `M1_TRACE_HISTORY` chỉ để chẩn đoán bounded. `M1_ACK_DELAY_TICKS=2` là đối chứng ACK trễ; không dùng mặc định cho plan đã pin. Các entrypoint explicit nằm trong `test/b23_m1_*probe.py` và pair.py, không được mặc định pytest thu giống `test_*.py`.

**Probe FAIL có chủ đích giữ nguyên.** `b23_m1_selector_oracle_probe.py` pilot phase75 model sai cutoff (2PASS/1FAIL); `b23_m1_geometry_edge_probe.py` geometry không đủ ở phase15 (2PASS/1FAIL); default matrix unsplit có aggregate FAIL vì không commit, giữ lệnh/metadata tại lịch sử. Không đưa chúng vào focused suite, không xfail, không sửa expected theo observed. Các XML setup lỗi được lưu `_b23/m1` và đánh lịch sử, không cộng test counts.

**Lượt kiểm corrective mới.** Source `f05eca8` + diff test hiện hành, focused command ở trên exit0, **66 PASS**, 20.11s; XML SHA256 `f1207c978d9f253242aa264b6dfcd75311e869100294a9deb8adda89c5f64111`, log SHA256 `05147de0621c2f81aee66c9f6476e234082347c3abb05e1a00251788c59a0840`. Cross-case projection SHA `9f4adafcc1a03db18ccce3dda3e75044c29751c1b24e51505dfbf6cc7ce7ee0e`. Không cộng 66 với 383/91/270 cũ vì có test trùng. Không thay scheduler, oracle, gate, selection hoặc assertion matrix trong lượt này nên dùng lại v2/full-selection270 có SHA trong lịch sử; test mới tham số route chỉ dùng khi được truyền riêng.

## Điểm chưa đạt và quyết định cần Workspace/Owner

| Điểm | Evidence có / thiếu | Vì sao không giải trong vòng offline cuối | Quyết định |
|---|---|---|---|
| Full reset cross-case W0/W1/reuse | Source table đầy đủ, unit/historical raw; chưa cùng schedule từ reset start | Fixture hiện seed observation0; chưa thực hiện thêm reset/executor/physics lifecycle trong bounded corrective này; đây là giới hạn thực hiện, không phải thiếu quyền offline | Chấp nhận giới hạn FINAL01 hay giao work package fixture reset riêng |
| Full oracle diagnostic on/off | Holder subprobe thật so được, full flags/source mapping | Constructor cần Context/nodes/DDS/executor và runtime producers; không launch ROS theo scope | Workspace chốt phạm vi offline đủ hay kế hoạch runtime riêng |
| Oracle độc lập lịch sử | Fixed-plan trước phiên, model có holdout và phản ví dụ | Không thể biến lịch đã quan sát thành chưa quan sát; báo đúng nguồn model | Audit chất lượng/giả định model, không yêu cầu hồi tố independence |
| Queue failure cleanup | Production session/stop/close_context + gate C++ counterexample | Production giữ nguyên theo M1; sửa là M2 | Chốt thiết kế closing evidence failure tại M2 |
| Full campaign verifier | Source/soak synthetic và checker/full stream M1 | Không tự thay verifier hoặc tiêu chí acceptance | Chốt checker authoritative, dữ liệu bắt buộc và integration M2 |

**Đề nghị trạng thái INCOMPLETE cho M1 do giới hạn FINAL01 reset/full diagnostics còn rõ ràng**, đồng thời gói corrective đủ để Workspace final audit và chọn M2. Đây là một vòng cuối theo disposition, không tự mở nghiên cứu tiếp. PLAN_UPDATE_PROPOSAL giữ work package B2.3/M1, candidate corrective, IMPLEMENTED_OFFLINE_ONLY/PENDING WORKSPACE FINAL AUDIT; không sửa ledger chính thức.

---

# Lịch sử M1 trước vòng FINAL corrective

Các mục dưới là lịch sử theo từng source SHA. Những kết luận/counters bị supersede được giữ để truy xuất. Trạng thái và bảng phía trên có thẩm quyền mô tả công việc corrective hiện tại.

> **Correction causal matrix:** native ingress row của matrix cũ được ghi trước C++ gate Enqueue; các kết quả cũ giữ làm lịch sử. Matrix causal đã được chạy lại sau sửa; xem bảng v2 và kết quả tổng ở cuối report. Các probe policy riêng không dùng matrix giữ phạm vi đã ghi.

# B2.3 M1 — replay offline và giới hạn bằng chứng

**Trạng thái: IMPLEMENTED_OFFLINE_ONLY, CHỜ AUDIT M1.** Kết quả hiện hành gồm 270 lịch policy fixture, oracle theo giả định scheduler fixture, A–G và đối chiếu bốn ledger như tổng hợp cuối report. Oracle được dựng sau quan sát lịch cũ; kết quả không tự chứng minh tính độc lập lịch sử. Kết luận hoàn tất M1 thuộc audit/Owner; không đặt runtime làm điều kiện để đánh giá công việc offline. Source production được đối chiếu tại `3e9486b8da94e3f2e0fd5329d785d6e2edb4f36f`; không sửa production, không launch runtime. Nhánh làm việc `roadmap-b-b23-local-training-integration`. Kết quả dưới đây không phải R01a PASS, không phê duyệt campaign hay robot thật.

Các mục dưới ghi theo thứ tự phát triển tại từng base; mô tả thiếu coverage của giai đoạn đầu được cập nhật bởi các mục sau. Bảng đối chiếu A–G và kiểm tổng ở cuối là tổng hợp hiện hành.

## Ma trận 270 lịch

`ros2_ws/src/mecanum_nav_rl/test/test_b23_m1_replay.py` tạo đủ tích Descartes: 10 pha 0–90 ms bước 10 ms × 3 độ trễ native 0/1/2 nhịp vật lý 10 ms × 3 độ lệch Safety −10/0/+10 ms × 3 độ lệch Final −10/0/+10 ms. Worker ROS và steady có hai biến đồng hồ riêng và có test cho phép từng đồng hồ tiến độc lập. Trong riêng 270 lịch cả hai tiến cùng lượng khi poll, ROS chỉ cập nhật theo nấc 10 ms; Safety offset chỉ dịch clock đọc ở thời điểm tick, Final offset chỉ dịch header stamp so với clock worker. Không cộng hai offset như một clock. Native được đưa vào bảng sau số nhịp đã chọn. Đó là **mô hình giả định**, không phải lịch ROS/DDS đo được; chưa xác minh tính khả thi của từng tổ hợp với executor và causal ordering thực. Không mô phỏng timer Safety định kỳ, backlog DDS hay biến thiên scheduler.

Mỗi lịch gọi `TrainingWorkerIO.align_policy_step_launch_window` và `until` production từ source, với adapter, native ledger, clock và publisher port giả. Mô hình dự báo độc lập từ lịch được tính trước, không dựa outcome của production: **40 chọn được native, 230 timeout**; assertion yêu cầu chính xác cả hai nhóm. Khi chọn, test kiểm source sequence hiện hành, full native key, cùng scan window và bound tuổi. Khi timeout, kiểm đúng phase/deadline, không ghi nhận chọn. Lượt kiểm alignment riêng kết thúc callback giả bằng exception ngay khi chọn. Lượt nối thứ hai chạy cùng 270 lịch: 40 lịch chọn đi qua `LocalTrainingB1Adapter.begin_step`, `EpisodeLifecycle`, `BackendControlSession.transact(OP_BIND_PENDING_STEP)` và core abort thật, sau đó `OP_INHIBIT` qua session thật với port/ACK giả và dọn client owned calls; 230 timeout không mở B1 hay phát RPC. Đây là abort/cleanup **fixture**, không chứng minh native application hay cleanup runtime. Một mô hình có thể cùng sai với giả định fixture; không coi bảng 40/230 là dự báo tỷ lệ runtime.

Các phép thử bổ sung trực tiếp dùng API production: 20 ms headroom và 100 ms native freshness, hai clock freshness 200 ms, residence R02b 40 ms, đều có −1 ns, đúng biên, +1 ns. 40 ms là contract residence của R02b, không suy sang mọi receipt R01a. Kiểm clock độc lập chỉ chứng minh fixture có thể điều khiển riêng; chưa quét rollback/freeze ROS trong toàn ma trận.

## Đối chứng đã chạy và còn thiếu

- Suite nguồn liên quan chạy các test `test_b23_*` và `test_local_training_{ingress,reset,safety,coordinator}.py`, gồm test queue full/writer error, FIFO/expiry/cancel, scan/physics và transaction hiện có. Các case này độc lập với ma trận; không mặc định mỗi case được ghép với từng lịch.
- Một lịch được nối từ alignment tới BIND session và `EpisodeLifecycle.commit_step` thật với `StepCommitCandidate`, receipt và contact test-only; backend ACK là giả, không qua `policy_step` hay chứng minh application native/bốn ledger. 17 fixture hiện có kiểm thứ tự policy step và W1; một số thay alignment bằng port giả. Đã thử bỏ mock alignment trong fixture `test_policy_step_orders_ack_sample_issue_safety_application_and_commit`: lần đầu thiếu `ingress.receipts`; sau thêm danh sách rỗng, cả `ready` và `near_scan_cutoff` timeout vì fixture không cung cấp native receipt/nguồn output cần cho alignment. Script và log thử `_b23/m1/test_policy_link_probe.py`, `link-probe.log`, `link-probe-v2.log`; không suy lỗi production từ fixture thiếu producer. Đường `policy_step` này chưa được nối vào 270 lịch; đường B1/core abort riêng được nêu ở trên.
- Đối chứng cùng lịch pha0/delay0/offset0: marker writer giả tăng riêng steady 21 ms, ROS không tiến; đường nhanh chọn witness tuổi 0, đường chậm tới callback giả qua poll thông thường với witness >20 ms. Callback fixture dừng tại chọn; chưa chạy closure BIND thật để xác nhận retry, không coi đó là vi phạm Safety hay acceptance. Đây không phải phép đo latency writer thực.
- Đã thêm 3 đối chứng BIND ACK giả sai backend identity, REJECTED, QUEUED timeout; một đối chứng cancel pending rồi INHIBIT giả và thu owned call; một đối chứng receipt sai transition bị core B1 abort, không tiêu thụ receipt. Chưa có bảng đầy đủ receipt/ACK trước–sau snapshot và hủy, zero superseded, receipt trùng/mất/sai phiên/token/thứ tự, bốn sổ sai UUID/receipt, scan/noisy/contact mất/đảo iteration cho từng lịch. Chưa có ma trận R01a/R08/R09a diagnostic on/off hay phân loại lịch khả thi theo contract. Các mục đó **UNKNOWN**, không tính là PASS.
- Matrix và boundary chỉ là phép thử offline với port giả; không xác minh ROS graph, quyền điều khiển, native watchdog thật hoặc tính an toàn robot.

## Evidence bốn run, giữ riêng invocation

Đã đọc packet, worker events/result, cleanup ACK và assessment của từng run; rehash manifest + guard 0 mismatch cho từng run. File tổng hợp hash đầy đủ ở `_b23/m1/evidence-audit.json` trên máy thực thi; đây là checkpoint local, không phải evidence runtime mới.

| Run | Source | Invocation | Kết quả đọc từ evidence |
|---|---|---|---|
| `B23_R01A_W1_HEARTBEAT_505EC51_20261212_001` | `505ec51efd3736580628cfb6eec14ec7efd863b0` | `11ac480492a6406bb551adb984dfb195` | `INCOMPLETE`; reset 1 commit, observation 81D, POLICY alignment timeout; cleanup ACK cùng invocation. |
| `B23_R01A_RESETDIAG_BASE_20261211_001` | `6e5359676593053d5d22702d5d3be2a3b4b8cdac` | `40e0402a37a64c6cb3fedef821395972` | `INCOMPLETE`, lỗi đầu native fault flags=4; không suy kết quả POLICY. |
| `B23_R01A_RESETDIAG_CAND_20261211_001` | `fe079dc9efdaf545b343ecd0a2312b7a4481ed48` | `e18225af44974b56b174f3ebbadfc805` | `INCOMPLETE`, lỗi đầu native fault flags=4; không suy nguyên nhân từ diff. |
| `B23_R01A_688BEA4_20261208_019` | `688bea448bb778b7cd99ce441af3241a2485dd26` | `fd66310ca3b7424b952e404da04d03df` | Runner báo `R01a_COMPLETED`, worker result 2 reset/1 POLICY; evidence thuộc SHA cũ, không áp verdict sang 3e. |

Trong 505, worker row 3504 ghi 8.120 checks, gồm 7.810 `superseded_safety_output`; worker row 2020 ghi forced tick sequence 63, native row 277 ghi ingress cùng sequence, worker row 2051 ghi receipt sau đó. Đây là các mốc cùng invocation của 505; chưa có bằng chứng poll/clock tại mọi lần kiểm để xác định duy nhất vì sao chọn hụt. Runner báo 11 forced ticks và timeout; không gán timeout chỉ cho khóa, writer hoặc selector.

Packet SHA / manifest SHA để định danh evidence lần lượt: 505 `20344b217f33a3a19cb64d3c480224cd71d6a0b096845d667d73c730789a5050` / `b3f4bccd31e40ec46c5242934a51b37563087cbb5c5c520880694dd6b02bcccc`; A `3c8b8e64e4a67ef73b8b7282c807a2d8a33dbdea75f24ee5837ca2f63f267508` / `e757380661cdf5bea521ee44ac7eda187492ba31407afcab2f2b770da1b04ea9`; B `f13f7aa48f8227af2106b5368be4f49cbe38247ffb81d9cc3f9f1195711944af` / `79bac59baa53764a23e51ec7d2fd1362530ab689a710302eb215932a0c166a34`; 019 `6bb6c03b3af59a5b96be813d7ac610094ac123ae51a431156a07c331dee99dfb` / `6ad4dae9d14c86d171b3859b0e18aba1d27f563cedf670e6ca67981ea47c3fca`.

Không ghép timestamp, receipt hoặc identity giữa các run. Nguyên nhân quyết định của các timeout/fault vẫn chưa được chứng minh bằng replay này.

## Lệnh và kết quả offline

ROS interfaces được build riêng tại `_b23/m1/install` từ source hiện tại; không ghi đè `build/`, `install/`, `log/` của Owner. Chạy với ROS 2 Jazzy và interpreter `/home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` trỏ source `mecanum_nav_rl` và `mecanum_nav_bringup`, module origin được assert trong suite. Caches/JUnit/log tại `_b23/m1`, được exclude khỏi Git.

- Ma trận + biên: `pytest -q -p no:cacheprovider ros2_ws/src/mecanum_nav_rl/test/test_b23_m1_replay.py` — 564 PASS, JUnit SHA `b46941b907a5a32ecd5ae7afff01547ffe98aa07a1e4c7aeca9cf2503f891361`: gồm hai lượt 270 lịch, các biên và đối chứng BIND/abort/cleanup giả lập nêu trên.
- Suite liên quan sau bổ sung bringup vào PYTHONPATH: `1726 PASS`, JUnit SHA `3cba72376b8a384dbe97c45f22b8379f591d38f389b61a8eb30073cc3c043d26`; xem `_b23/m1/related-continuation-final.log` và XML tương ứng. Lần đầu thiếu `mecanum_nav_bringup`: 1427 PASS/6 FAIL import; giữ `_b23/m1/related.log`, không coi đó là lỗi production hay xóa lịch sử.
- 17 fixture transaction/fence được chạy riêng: `_b23/m1/transaction.log`, 17 PASS.

## PLAN_UPDATE_PROPOSAL

B2.3/M1, branch `roadmap-b-b23-local-training-integration`, base `81531176453ccd0a5edffb4c939de5d4c4ba0add` (source production `3e9486b8da94e3f2e0fd5329d785d6e2edb4f36f`): `IMPLEMENTED_OFFLINE_ONLY` cho alignment, B1/control session và abort với port giả, biên và các suite đã nêu; **M1 chưa hoàn tất**, chưa có verdict feasibility 270 lịch nối `policy_step`/application native và bốn ledger. Bước tiếp theo là fixture production nối native-first selection với control ACK, application, B1 và cleanup, cùng đối chứng liệt kê ở trên; giữ nguyên contract và không dùng kết quả cũ làm runtime acceptance. Runtime/campaign vẫn dừng.

## Bổ sung: một lịch `policy_step` hoàn chỉnh ở mức fixture

Tại base `626ce61e5a27041859a7d55acd07b17437cf4f93`, `test_b23_m1_policy_chain.py` nối một lịch đồng hồ ảo tới `TrainingWorkerIO.policy_step`, alignment, `BackendControlSession`, ingress, Safety adapter, `FinalTwistPublisherNode._on_accepted` và B1. Observation 0 được fixture dựng sẵn; transport, clock, native ACK và backend receipt/application là mô hình, không phải `ReceiptGate` C++. ACK được tạo sau request; application được tạo từ receipt Final đã phát, sau ít nhất một nhịp vật lý 10 ms. `asyncio.sleep(0)` chỉ nhường loop, không biểu diễn thời gian thực. Một lịch thành công ghi đủ bốn ledger và B1 commit; đối chứng bỏ application timeout không commit, ACK sai backend identity bị từ chối không commit.

Các ledger được so bằng `_check_fixture_books` **của fixture**, không phải campaign verifier production. Comparator kiểm identity, UUID, receipt và application theo clock fixture; hai bản sao ledger bị đổi UUID hoặc receipt không qua comparator. Cleanup do fixture gọi các component hold/inhibit/abort và thu owned calls; native INHIBIT là mô hình, không phải cleanup runtime. Các đối chứng A–G còn lại và việc nối toàn bộ 270 lịch qua `policy_step` chưa hoàn tất. Không suy feasibility runtime hay M1 hoàn tất từ lịch này.

## Đối chứng bổ sung trên cùng fixture policy_step

Tại base `252dbf03cc44c4cc4ea17c6908b65a518ea61096`, các receipt POLICY bị thay UUID transition, publisher, lifecycle hoặc source instance đều bị `LocalTrainingIngress` từ chối; trạng thái backend sai session cũng bị từ chối. Mỗi trường hợp không có B1 commit và chạy cleanup fixture. Đây là các mutation ở transport giả, không xác minh ReceiptGate C++. Comparator **test-only** cũng được thử khi thiếu application tương ứng trong bản sao ledger; không thay campaign verifier.

Một lịch giả giữ receipt POLICY tới nhịp sau: thời điểm receive chậm 10.000.001 ns so với phát (1 ns tách hai receive-clock), sau đó backend mô hình tạo application; `policy_step` timeout do lifecycle freshness và không commit. Lịch này không chứng minh watchdog thật, không bao phủ admission trễ hay tất cả E. ACK trong fixture chuẩn cũng được mô hình trả sau 10 ms.

Các thử nghiệm delay 0/5/25/100 ms tại event `POLICY_STEP_DEADLINE_ARMED` tiến clock đồng bộ và dừng producer giả trong khi delay; 0/100 hoàn tất, 5/25 timeout. Phép này **không đạt đối chứng writer D** vì producer không tiếp tục độc lập và không mô phỏng queue writer. Giữ log lỗi fixture E ban đầu `_b23/m1/policy-e1.log` đến `policy-e4.log`; không suy đây là lỗi production. B, C, D, các phần còn lại của E/F/G và 270 lịch qua toàn transaction vẫn chưa hoàn tất.

Trên cùng fixture đã bổ sung hai đối chứng riêng: ACK BIND mô hình đến sau 20 ms từ request, và application mô hình đến ít nhất 20 ms sau receipt. Cả hai lịch ghi bốn ledger và commit; điều này chỉ kiểm logic Python với ACK/application mô hình, không thay native watchdog hay tính khả thi ROS. Trong phép ACK chậm, fixture tiến clock đồng bộ và không chạy producer khác trong khoảng đó; không coi đây là scheduler cạnh tranh thực. Admission chậm một tick và B/C/D còn thiếu.

Từ base `a432923f8de44ec3e0ef327edf6135247920e8b9`, fixture thêm packet **giả cục bộ** `B23_M1_FIXTURE`, case R01a, để `policy_step` đi closure early-bind production. Lịch cơ sở hoàn thành B1; một lịch hủy khi BIND đang chờ fake Future, sau INHIBIT mô hình Future trả APPLIED trong <100 ms và gọi callback đã đăng ký: ingress vẫn inhibited, pending ACK rỗng, không POLICY issuance/receipt hoặc B1 commit. Native cancel và INHIBIT ở đây là mô hình, không phải kiểm C++ ReceiptGate.

Một lịch khác chủ động phát Safety tick mới ngay sau selection và trước callback fence production: callback trả `retry_alignment` trước BIND request; sau đó một BIND khác được gửi, fixture timeout do lifecycle freshness và không commit. Mutation tick được tiêm qua wrapper test; không suy mọi cuộc đua C được bao phủ. Các đối chứng B/C sâu hơn, D với producer chạy độc lập, phần còn lại E/F/G và 270 transaction vẫn chưa hoàn tất.

Từ base `a31ebbfe873b8048957de91dc72f785c610bf618`, bốn lịch writer D dùng `QueuedRunEvidence` production: sink giữ bằng Event tại `POLICY_STEP_DEADLINE_ARMED`, trong lúc đó producer/pump vẫn chạy theo clock ảo. Ngưỡng giữ 0/5/25/100 ms được nhả tương ứng sau 0/20/30/100 ms ảo trong fixture này (callback ACK đồng bộ có thể vượt mốc 5 ms); số event producer được enqueue trong lúc giữ là 0/4/18/87. Cả bốn đi đến B1 commit; riêng ngưỡng 100 ms, quyết định diễn ra trước nhả writer. Cả bốn cùng UUID, receipt key `55:18`, thứ tự request/ACK BIND và INHIBIT, và join bốn ledger theo comparator fixture. Sink gắn lại `collected_ns` ảo đã lấy tại producer; thời gian queue/writer thật và scheduling ROS không được mô phỏng. Queue-full và lỗi writer chưa được ghép vào fixture transaction, D chưa hoàn tất.

### D: lỗi queue và giới hạn cleanup fixture

Từ base `efbd0eaa57d1981b78c5ac71d54ba9ef23c7942c`, hai đối chứng trong cùng fixture `policy_step` ép queue đầy bằng cách giữ writer, hạ capacity test xuống một và thêm hai record test-only, hoặc cho sink ném `OSError` tại `POLICY_STEP_DEADLINE_ARMED`. Lỗi đầu lần lượt là `queued worker evidence capacity exceeded` và `queued worker evidence writer failed` (nguyên nhân `OSError`); không B1 commit. Local ingress bị inhibit, B1 đã abort, fake token rỗng và owned calls 0.

Cleanup tự viết của fixture gọi `BackendControlSession.inhibit`: `CONTROL_REQUEST` emit qua queue đã lỗi **trước** `_port.submit`, nên fake port không nhận RPC INHIBIT và không có ACK. Sau đó test gọi thêm `TrainingWorkerIO.stop` production với worker-join và `close_context` là stub: stop bắt lỗi INHIBIT, đi tới close_context, chuẩn bị `WORKER_CLEANUP` với `errors` chứa `inhibit`, nhưng chính lần emit record cuối cũng lỗi do cùng queue. Các lỗi gốc, cleanup và close được ghi riêng trong `_b23/m1/policy-qerror5.log`. Đây là phản ví dụ ở fixture và giới hạn quan sát, không chứng minh trạng thái native hay kết quả cleanup runtime; không xem `pump_joined` giả là bằng chứng tiến trình đã dừng. Cần audit contract/error path độc lập, không tự sửa production trong M1.

Từ base `a28f86404cc82044772d23270a7a3515c9f9e200`, fixture còn gửi lặp receipt POLICY cùng bytes: ingress chỉ phát một `RECEIPT_RECEIVED` cho mỗi key và transaction commit; cùng key nhưng bytes đổi bị từ chối, source sequence sai transition bị từ chối, không commit. Transport/producer vẫn là mô hình. Đối chứng mất receipt, đổi token, đảo thứ tự và bốn sổ bị tráo nhưng đủ số còn thiếu; 270 lịch vẫn chưa đi qua toàn transaction.

Từ base `5a6f34249f3ad56a7345ebe3b5dc7a0482304bbd`, bỏ delivery receipt POLICY tới ingress trong khi Final và application backend mô hình vẫn có: `policy_step` timeout chờ receipt, không commit. Với bản sao bốn ledger đủ số dòng, test đổi UUID, tráo commit key sang receipt khác thực sự tồn tại, và thay key application khớp bằng key khác; comparator fixture phát hiện khi nhận thêm `CommittedRLTransition.issued_receipt_id` độc lập từ kết quả in-memory. Trước khi thêm key này, comparator chỉ dựa ledger đã **không phát hiện** tráo sang receipt khác cũng hợp lệ cùng transition (`_b23/m1/policy-books1.log`). Không có kết luận rằng campaign verifier production hay bộ ledger lưu bền tự phát hiện được tráo đó; đối chứng G mới ở mức fixture, cần audit source/evidence riêng.

## Thăm dò 270 lịch qua `policy_step` — FAIL, chưa phải nghiệm thu

**SUPERSEDED:** bản probe và kết quả tại đoạn này dùng thời điểm gửi BIND thay cho `bound_steady_ns` để mô hình revoke. Giữ lịch sử; dùng kết quả boundary-corrected ở mục cuối để đối chiếu.

Tại base `807296d84c6bf9e7d2eb757c80729f3cc5d0c3dd`, `ros2_ws/src/mecanum_nav_rl/test/b23_m1_policy_matrix_probe.py` tái lập tích 10 pha × 3 độ trễ native × 3 pha Safety × 3 offset Final. Test gọi `policy_step`, ingress, Safety, session và B1 production; observation0 dựng sẵn, packet B23_/R01a chỉ là fixture, transport/ACK/native application và INHIBIT là mô hình, không phải ReceiptGate C++. Steady tiến theo poll/sự kiện; ROS tiến 10 ms khi physics tick. Safety giả phát mỗi 20 ms (−10 và +10 tương đương modulo 20); offset Final được mô hình thành trễ transport 0/10/20 ms sau Safety, không đổi header clock. Native ingress trễ 0/1/2 tick, application không trước ingress và ít nhất một physics tick sau receipt; ACK Future đến sau request một tick trong khi scheduler tiếp tục. Một số mốc được cách 1 ns để tách callback; thứ tự event cùng hạn là quy ước fixture.

Chạy đúng file tường minh bên dưới: **270 case không commit** và test tổng **FAIL** vì yêu cầu ít nhất một commit. Cụ thể 120 timeout chờ SAFE_STOP application trước pending, 120 timeout native SAFE_STOP trong bind window, 30 từ chối `R08 latest backend state is not a fresh healthy zero`. 270 case kiểm không có B1 commit giả; timeout/fault kiểm local hold/inhibit, abort B1, fake token rỗng, không fake RPC chờ và không lỗi cleanup fixture. Không tuyên bố cleanup native hay runtime. Không có oracle độc lập dự báo success/timeout cho từng lịch; tính khả thi với DDS/executor/native thật là **UNKNOWN**, không gọi 270 case là PASS nghiệm thu. Điều kiện ≥1 commit giữ nguyên, không xfail.

Một lịch `mx_0_0_-10_-10` cho thấy giới hạn model: exact native receipt `55:11` ở 2.170 s steady, ACK giả 2.180 s, observer thấy receipt và application 2.182 s, nhưng sau admission status mới 2.190 s có `applied_receipt_valid=false`, nên R08 từ chối; fake INHIBIT ACK 2.200 s. Backend source `backend_system.cpp:4585–4605,4689–4692` phát application pending trong một status rồi reset; việc toàn bộ model timeout vẫn không chứng minh lỗi hệ thống hay tính khả thi của lịch thực. Log fixture từng event có SHA `4772ef04eaef066245dcea72a15cf1a21d8ea5cba15bd8405b952e39e4e66dbb`; không ghép sang run runtime.

Test probe có tên không khớp `test_*.py`, không tự thu thập trong suite mặc định; kiểm collection `0 selected, 2748 deselected` (exit 5). Không đưa raw fixture vào Git. Lệnh cụ thể (tạo output trong `_b23/m1`):

```bash
source /opt/ros/jazzy/setup.bash
source _b23/m1/install/setup.bash
PYTHONPATH="$PWD/ros2_ws/src/mecanum_nav_rl:$PWD/ros2_ws/src/mecanum_nav_bringup:$PYTHONPATH" \
PYTHONDONTWRITEBYTECODE=1 /home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python -m pytest -q -s -p no:cacheprovider \
  --basetemp=_b23/m1/policy-pytest-portable-full --junitxml=_b23/m1/policy-portable-full.xml \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_policy_matrix_probe.py
```

Kết quả lệnh: `1 failed, 270 passed`, exit 1; JUnit SHA-256 `6d7fffe0cf4bfa602f1d42e7ec2cae14ccf7102ced9dc7d12be34f97c2bba585`, log SHA-256 `ae38a4eeeaa06dce8944299d99481ff9ee4a2cd546dd3f6e873f391d25c70c9f`. Chọn basetemp mới khi chạy lại để giữ artifact trước. Bước tiếp theo là có lịch có căn cứ đạt BIND/application/B1 với scheduler mô hình đúng hơn và oracle feasibility độc lập, cùng các đối chứng còn thiếu; không hạ ngưỡng hay đổi production. `PLAN_UPDATE_PROPOSAL`: B2.3/M1, nhánh công việc và base như trên, evidence `IMPLEMENTED_OFFLINE_ONLY`, blocker là oracle khả thi/expectation và 0 commit trên model; campaign/runtime vẫn dừng, M1 chưa hoàn tất.

### Một lịch có expectation và hai thứ tự callback

Từ base `55c3a0e45ce866d3fdffeaf67c177fea101c3e54`, probe có thêm chế độ test `M1_BACKEND_SPLIT=1`: backend status và GroundTruth được giao bằng hai callback giả độc lập thay vì xử lý liên tiếp không nhường loop. Việc hai callback có thể có thứ tự khác là phù hợp với hai executor riêng ở `b23_runner.py:6841–6850,6887–6896`; không chứng minh scheduler/DDS runtime sẽ tạo thứ tự đó. Khi cùng hạn, model tiến steady tối thiểu 1 ns, giữ ROS theo physics. Native và packet vẫn giả.

Đã đặt expectation trước lần kiểm lại cho duy nhất `mx_0_0_-10_-10`: ở ordering không tách, latest backend đã mất application nên kỳ vọng đúng `RuntimeError: R08 latest backend state is not a fresh healthy zero`; ở ordering tách, exact application còn current khi admission được quan sát nên kỳ vọng transaction commit. Cả hai test riêng PASS: ordering tách đi qua POLICY application và B1, chọn receipt `55:15`, đối chiếu bốn ledger và `CommittedRLTransition.issued_receipt_id`; fake cleanup sau INHIBIT giao nốt callback backend đến hạn, bốn hàng đợi fake rỗng, không cleanup error. Đây là expectation có căn cứ từ trace thăm dò và source, **không phải oracle độc lập cho 270 lịch**. `policy-split-final.xml` SHA `a784e90ac0743fb4c216ca570775b41fe190a986ccc7f2c6eb1730506781e7d8`; `policy-unsplit-final.xml` SHA `2d5420c0c8a18a737be767fdb34e469d9a588135c86aa745b792e776c7a61a6b`.

Một lần thử ép mọi hàng đợi model rỗng ở pha0 (`_b23/m1/policy-mx26.log`) cho thấy **22/27 case** còn event Final/native sau fake INHIBIT; không xóa các event để giả nhận cleanup hoàn tất. Chỉ lịch commit nêu trên đã drain callback backend đến hạn và kiểm queue rỗng; còn lại cần mô hình teardown và oracle hợp lệ. Matrix mặc định đã ghi ở trên vẫn FAIL, không được thay kết quả bởi một lịch xanh; chưa chạy lại 270 với ordering tách. Lệnh tường minh cho lịch commit:

```bash
M1_BACKEND_SPLIT=1 PYTHONPATH="$PWD/ros2_ws/src/mecanum_nav_rl:$PWD/ros2_ws/src/mecanum_nav_bringup:$PYTHONPATH" \
PYTHONDONTWRITEBYTECODE=1 /home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp=_b23/m1/policy-pytest-split-final --junitxml=_b23/m1/policy-split-final.xml \
  'ros2_ws/src/mecanum_nav_rl/test/b23_m1_policy_matrix_probe.py::test_m1_real_policy_step_one_virtual_schedule[mx_0_0_-10_-10]'
```

Lệnh dùng ROS setup và `_b23/m1/install/setup.bash` như trên, cần basetemp mới nếu chạy lại. B2.3/M1 vẫn `IMPLEMENTED_OFFLINE_ONLY`, 269 lịch không có oracle outcome độc lập, teardown model và A–G còn thiếu; không runtime.

### Sửa boundary model SAFE_STOP / pending bind

Từ base `0ceff91199d2051b891e50d0076ebc4ecfa22a79`, sửa lỗi fixture: so native receive với `bound_steady_ns` tại fake APPLIED, thay vì thời điểm gửi BIND. Source `receipt_gate.cpp:295–298` giữ pending khi receive ≤ bound. Regression model kiểm native arrival trước request, giữa request/bound, đúng bound, sau bound và khi chưa bound; đây kiểm helper fixture, không chạy ReceiptGate C++. Một lịch ở từng ordering vẫn đúng expectation đã nêu.

Chạy lại 270 ordering mặc định với cùng lệnh probe: **1 failed, 271 passed**, exit 1; 271 gồm 270 kiểm no-commit và một test boundary, test tổng FAIL vì 0 commit. First error: 120 SAFE_STOP application timeout, 120 native bind window timeout, 30 R08 current backend reject. JUnit SHA `52a68ca53bfcee896eb8ef0246df8d11e7b4d9a856921e35141fbb6020ed59e9`, log SHA `39761bb7d1c4a4237510ecf1b27bf708507be150413398cee2b6683a6558f19f`; một lịch unsplit + boundary XML `6adaf6f9254038163a5d44e2f039c240c878458c6b9626a288fbb6839b7ef059`, split XML `52acf1fde8111b5196575248b1308628b8f44ced9845f4e5c153ddd3351339c3`. Các số trùng lượt superseded là kết quả kiểm lại, không khôi phục tính hợp lệ model cũ. Không có oracle outcome hoặc feasibility độc lập; fake cleanup có thể còn Final/native event, không chứng nhận teardown runtime. Chưa quét 270 ordering tách, M1 chưa hoàn tất.

### Quét 270 ordering tách và teardown của model

**SUPERSEDED:** model trong mục này thiếu heartbeat lifecycle vào ingress; giữ kết quả lịch sử và dùng kết quả heartbeat-corrected ở mục cuối.

Từ base `49617d74e1be55487a755e1f20e15125571dd45b`, trong riêng `M1_BACKEND_SPLIT=1` fixture dừng timer model, giao các callback Final/native/backend/RPC đến hạn, và mô hình hóa fake APPLIED INHIBIT: receipt được giả định đã vào gate được ghi `invalidated_in_gate`; receipt chưa tới được giữ tới thời điểm native due rồi ghi `rejected_after_inhibit`. Căn cứ hành vi C++ là `backend_system.cpp:2926–2933` và `receipt_gate.cpp:30–33,433–444`. Journal được in từng case trước khi xóa khỏi hàng đợi **mô hình**; không phải evidence của C++ hay cleanup runtime. Bốn hàng đợi event và hàng receipt fake được assert rỗng; giả định timer/process dừng và native gate của model chưa được xác minh trên Gazebo. Điều này thay thế giới hạn 22/27 hàng đợi fake còn pending ở thử nghiệm trước, chỉ trong model mới.

Chạy 270 lịch ordering tách trên chính file portable: **22 commit, 248 timeout** (120 SAFE_STOP application trước pending, 120 native bind window, 8 lifecycle freshness). Mỗi commit qua policy_step/B1 và comparator bốn ledger fixture; mỗi timeout không commit, B1 abort, local inhibit/hold, fake RPC không còn chờ và queue model được xử lý như trên. Kết quả `272 passed` gồm 270 case, kiểm boundary và aggregate; journal có 270 case, 211 receipt fake invalidated và 188 fake rejected. JUnit SHA `36c65a4e0bc3b6e3240782dc0ba31c658ea710197f15225ebbcae4874bfad5db`, log SHA `151f85e90c26db6e0846dbaeac7fdc5056a45330182ced66204585518b3caee8`. Đây là **PASS invariant của fixture**, không phải dự báo tỷ lệ runtime: ngoài lịch chỉ định, 269 outcome chưa có oracle độc lập, feasibility các lịch vẫn UNKNOWN, fake gate và teardown không thay bằng chứng native. Không đóng M1.

Lệnh dùng ROS và `_b23/m1/install` setup như trên, với `M1_BACKEND_SPLIT=1` và path probe tường minh; trong lần kiểm ghi `--basetemp=_b23/m1/policy-pytest-teardown-portable-full --junitxml=_b23/m1/policy-teardown-portable-full.xml`. Chọn basetemp mới để giữ artifact. Đường default không tách giữ riêng, aggregate lần full gần nhất vẫn FAIL như mục boundary; sau sửa teardown đã kiểm lại một lịch default, chưa chạy lại cả 270 default. `PLAN_UPDATE_PROPOSAL`: B2.3/M1, branch công việc, base trên, `IMPLEMENTED_OFFLINE_ONLY`; còn oracle độc lập, feasibility, các đối chứng A–G chưa đủ và native/runtime evidence, bước tiếp là kiểm các phần đó; không khởi động campaign.

### Admission/token trên một lịch policy fixture

Từ base `d67ded139ac8e6acde96119c711643bdc3cd6ecd`, đổi token chỉ ở transport tới native **giả**: fake gate từ chối token khác slot, Safety nhận input gốc, fake backend không tạo POLICY application; `policy_step` timeout và không B1 commit. Đây là kiểm hậu quả qua Python production với gate mô hình; so sánh token của ReceiptGate C++ là contract đối chiếu, chưa chạy native.

Một lịch khác giữ token đúng, giao native admission giả sau ít nhất 10 ms trong khi Safety nhận input gốc trước; transaction commit và comparator fixture join bốn ledger. Một input fake còn tới sau fake INHIBIT được ghi `late_after_inhibit` và loại khỏi hàng fake sau khi tới hạn; không suy cleanup native. Các delay/clock khác và acceptance/watchdog thật chưa được chứng minh. Hai case và các baseline liên quan nằm trong suite nguồn, M1 chưa hoàn tất.

### Hai clock trong policy fixture

Từ base `ea6c4ff43e4bb97a7e658ddaccccd43b22f916fe`, ba đối chứng dừng producer giả trong `pause` và điều khiển hai clock riêng: ROS đứng/steady tiến gây timeout đúng phase `fresh inhibited safety-input native drain`; steady đứng/ROS tiến gây `worker pause did not advance monotonic clock`; ROS lùi/steady tiến gây `ROS clock rolled backward`. Clock được chụp tại lỗi trước cleanup fake, ba case không B1 commit. Đây là kiểm `TrainingWorkerIO` cùng ingress/Safety fixture, không mô phỏng producer vẫn hoạt động trong clock lỗi hoặc ROS/DDS/runtime; chưa bao phủ toàn bộ rollback/restart hợp lệ.

### Lifecycle heartbeat trong model split

**SUPERSEDED:** fixture trong mục này đặt lại Safety source sequence sau hai receipt observation0 dựng sẵn; xem correction continuity ở mục cuối.

Từ base `422abcd57647b5e6a7125e3ad1c213d481e68ad8`, sửa riêng model split: tạo heartbeat lifecycle mỗi 200 ms ROS tới `LocalTrainingIngress.bind_lifecycle` và Safety adapter; `safety_lifecycle_node.py:32` dùng timer 0,2 s. Model trước không refresh lifecycle ingress và gửi lifecycle Safety ở mỗi physics tick. Test phase90/native0 so 9 lịch: model cũ không commit do timeout trong 3 lịch; chỉ thêm heartbeat ingress nhưng giữ cadence Safety cũ cho 3 commit/6 timeout, cùng mapping với model heartbeat 200 ms cho cả ingress/Safety. Đó là đối chứng fixture, không khẳng định nhân quả cho mọi lịch hay ROS runtime. Một expectation phase90 được đặt trước lần portable rerun: `mx_90_0_-10_-10` phải commit và đã thấy heartbeat; test riêng PASS, XML SHA `7bf9024ef8e534537780d837d54e969aaf6384ae3316b735e597c96a8821c81b`.

Chính probe portable ordering split chạy đủ 270: **30 commit/240 timeout** (120 SAFE_STOP application, 120 native bind window), **272 passed** gồm boundary và aggregate; fake teardown journal 217 invalidated / 188 rejected. JUnit SHA `741b2af4d11f12c2cc57ae59c7176da890d0e1d3dfe5cb420efc1dc2671c35ae`, log SHA `0a94abefe209001cbb7677e9a0c8c1d30ee02e66b0a6c42cdbdee6a5024e364a`. Đây là invariant fixture, fake ACK/gate/teardown, hai directed expectation được hình thành từ trace khảo sát; 268 lịch còn lại chưa có oracle độc lập và tính khả thi ROS/DDS/native UNKNOWN. Không suy 30/240 là tỷ lệ thực và không đóng M1. Model default không tách giữ nguyên; full gần nhất vẫn FAIL như mục boundary, không chạy lại toàn bộ default trong lượt này. Lệnh split như mục trước, với basetemp `_b23/m1/policy-pytest-hb-portable-full` và JUnit `_b23/m1/policy-hb-portable-full.xml`.

### Sequence receipt tại ingress

Từ base `923366bb8b8a19fec5b1f3cda5d8bfc9593bf0e1`, trên cùng policy fixture, đổi final publication sequence thành key cũ với bytes khác bị ingress production từ chối; giữ receipt POLICY đầu rồi giao receipt sau trước, tiếp theo receipt đầu, bị từ chối source/order/context. Test kiểm sequence sau lớn hơn trước; cả hai không B1 commit và fake cleanup hoàn tất. Reorder chỉ được tiêm tại transport Python; không suy DDS, ReceiptGate C++ hay runtime.

### ReceiptGate C++ offline độc lập

Tại source `e14aea27d237a230d8934f876492f7dbdb31d7fa`, biên dịch trực tiếp `receipt_gate.cpp` và test gtest hiện có vào `_b23/m1`, không sửa production hay build/install của Owner. **37/37 PASS**, gồm token sai/rỗng/trước bind, SAFE_STOP nhận trước và sau pending bind, sequence/duplicate/queue, watchdog và reset fence. Source SHA-256 `f5a38d61aae2a796be009fb9df8b8f187bdf17669e18cd20c1eb4ba5e995e60d`, test SHA `863a3e4390128ac15042723f9f4d2a5d850de0c2426020f27e0afc43b6641541`, JUnit SHA `9c1a9222db4ccdb831fd73ccb7996f214fad9a1d3b418ffbbe17c8a890fdda66`. Lệnh:

```bash
g++ -std=c++17 -O2 -pthread -I ros2_ws/src/mecanum_sim_backend/include \
  ros2_ws/src/mecanum_sim_backend/src/receipt_gate.cpp \
  ros2_ws/src/mecanum_sim_backend/test/test_receipt_gate.cpp \
  -lgtest_main -lgtest -o _b23/m1/receipt-gate-offline
_b23/m1/receipt-gate-offline --gtest_output=xml:_b23/m1/receipt-gate.xml
```

Đây kiểm ReceiptGate C++ thực bằng unit test độc lập; chưa nối gate C++ vào 270 lịch/policy_step Python, không xác minh plugin/Gazebo, RPC hay cleanup native. Không dùng 37 PASS để đóng M1 hoặc chấp nhận runtime.

### Correction sequence của observation0 fixture

Tại base `b14ffe3ad291aa9a13546fc3d3e1b8ccb39f09ce`, phát hiện hai fixture đã dựng observation0 từ SAFE_STOP source sequence 1, 2 rồi khởi tạo Safety adapter về 0: zero kế tiếp có source sequence 1 dù cùng source instance. ReceiptGate C++ không chấp nhận chuỗi đó. Đã sửa fixture để Safety tiếp tục từ sequence lớn nhất của hai receipt, và assert mỗi SAFE_STOP publication sau đó tăng đúng một. Đây là state được dựng của observation0, không chứng minh hai receipt ban đầu đã do Safety/Final thật phát.

Hai regression ReceiptGate C++ mới kiểm 1,2,3 được nhận và 1,2,1 fault `safe_stop_source_sequence_gap`; build trực tiếp như lệnh C++ ở trên, **39/39 PASS**, XML SHA `9924292538a022444f7f5c9f592bc2ea9d5a082ad3a2002fb8f480f2fb7d8560`. Suite Python policy + replay **598 PASS**, XML SHA `9cbd73a1e52b11b4f366d4e060a812ca8cc8f513e98af4cf4847bd70eafafbcd`. Quét lại 270 split + heartbeat: **30 commit, 240 timeout native bind window**, 272 PASS invariant, XML SHA `26fc03ff38e169d05f3a5af91eb2cad91e15e86dcd9ab3bf1fc0d3f6a88651a5`; fake teardown journal ghi 245 invalidate/198 reject. Bảng model 30/240 cũ ở mục trước bị supersede dù cùng số tổng: phân loại lỗi cũ không còn áp dụng. Default ordering full trước cũng dùng sequence sai, chưa chạy lại.

Native ReceiptGate chưa được nối vào `policy_step` hoặc matrix: regression C++ là độc lập; fake transport, ACK, backend application/gate và cleanup vẫn là model. Hai directed expectation dựa trace, 268 lịch còn thiếu oracle độc lập và feasibility thực UNKNOWN. Không suy `272 passed` là M1 PASS hoặc Gazebo PASS; tiếp tục nối gate thật và các đối chứng còn thiếu, không sửa production hay chạy runtime.

### Bridge thử nghiệm ReceiptGate C++ trong policy fixture

Tại base `6ebe4eee2c790aed91001c7a9b43e27bdae31dcc`, hai lịch riêng normal và early-bind nối `policy_step` production với `ReceiptGate` C++ thật qua C ABI chỉ dành cho test. Hai SAFE_STOP observation0 được dựng trước và qua `Enqueue`/`ConsumeNext`; mỗi receipt do Final fixture phát được enqueue, physics fixture gọi `ConsumeNext`, chỉ disposition `Applied` mới tạo backend application để ingress/B1 kiểm. Bind đặt expected step/token, Safety callback gọi `RecordPolicyAdmission`, mỗi tick kiểm watchdog; cleanup fixture gọi `Invalidate` và kiểm fault/queue rỗng/không pending. Hai lịch đi đến POLICY application và B1 commit, với bốn ledger được checker fixture đối chiếu. **2/2 PASS**; suite policy/replay cũ **598 PASS**. Trace gate từng lịch trong basetemp; đây là evidence offline, không phải verifier độc lập.

Giới hạn: transport, service request/ACK, physics ticks và status vẫn là model; observation0 và hai receipt đầu được dựng sẵn. Bridge cung cấp session/config/lifecycle cố định của fixture; helper kiểm các trường receipt thực tương ứng trước khi chuyển sang C++, không kiểm sai session native qua bridge này. Không khẳng định plugin Gazebo, ROS/DDS, cleanup production hay matrix 270 đã dùng C++ gate. Các lịch còn lại và oracle độc lập vẫn chưa hoàn tất; M1 chưa đóng.

Lệnh build và chạy độc lập (ROS Jazzy và prefix fixture được setup trước):

```bash
g++ -std=c++17 -O2 -shared -fPIC -I ros2_ws/src/mecanum_sim_backend/include \
  ros2_ws/src/mecanum_sim_backend/src/receipt_gate.cpp \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_receipt_gate_bridge.cpp \
  -o _b23/m1/receipt-gate-bridge.so
source /opt/ros/jazzy/setup.bash
source _b23/m1/install/setup.bash
PYTHONPATH="$PWD/ros2_ws/src/mecanum_nav_rl:$PWD/ros2_ws/src/mecanum_nav_bringup:$PYTHONPATH" \
  PYTHONDONTWRITEBYTECODE=1 /home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python -m pytest -q \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_native_gate_probe.py \
  --basetemp=_b23/m1/native-bridge-packaged-final --junitxml=_b23/m1/native-bridge-packaged-final.xml
```

Probe được gọi tường minh, không tự thêm vào suite mặc định. Không sửa production, không launch hoặc tạo runtime packet.

### Ma trận split với ReceiptGate C++

Từ base `fd4fd8c8a6869a01769b2a68535f4d6f428048e9`, bật riêng `M1_NATIVE_GATE=1` cùng `M1_BACKEND_SPLIT=1`: transport fixture đưa receipt vào `Enqueue` đúng thời điểm đến đã mô hình hóa; nếu cùng thời điểm ACK, scheduler xử lý receipt trước ACK. Physics fixture gọi `ConsumeNext`; chỉ `Anchored`/`Applied` mới tạo backend application. `SetExpectedPolicyStep`, `RecordPolicyAdmission`, watchdog và `Invalidate` gọi C++ thật; bốn ledger vẫn kiểm bằng checker fixture. Clock, RPC/ACK, DDS, physics, receipt observation0 và backend status là model. Sau inhibit, receipt chưa tới được journal giả ghi reject, **không** gọi C++ cho receipt đến trễ đó; không coi đây là kiểm cleanup plugin hay chứng minh xử lý receipt sau shutdown.

Đã chạy đủ 270 lịch, cộng 2 test invariant: **272 passed; 30 commit, 240 timeout**, tất cả timeout ở `post-cutoff native SAFE_STOP ingress with POLICY bind window`. Có 270 trace gate tách biệt: mỗi trace ghi `Invalidate` với faulted/queue rỗng/không pending; tổng 30 bind, không `ConsumeNext` trả disposition fault. Trên lịch commit, receipt key của B1 phải có `Applied` trong trace gate. XML SHA256 `666dbf97dbd15731662a6289b0b2301647cf771ac51ed6b04ec33b2a070d8895`, log SHA256 `57e5cfb353a3af1796e07122e76d78741f88ad70c2e0fd0`; trace và log nằm trong `_b23/m1/native-matrix-full`. Hai lịch định hướng của model gate giả vẫn PASS khi không bật `M1_NATIVE_GATE`.

Đây là quét thăm dò với scheduler và fixture nêu trên, không phải acceptance, không có oracle độc lập cho phần lớn lịch và không chứng minh tính khả thi DDS/ROS hay chạy native plugin. Việc tổng 30/240 giống model cũ không chứng minh hai model tương đương; thời điểm enqueue/consume khác model cũ. M1 chưa hoàn tất.

```bash
source /opt/ros/jazzy/setup.bash
source _b23/m1/install/setup.bash
M1_BACKEND_SPLIT=1 M1_NATIVE_GATE=1 \
  PYTHONPATH="$PWD/ros2_ws/src/mecanum_nav_rl:$PWD/ros2_ws/src/mecanum_nav_bringup:$PYTHONPATH" \
  PYTHONDONTWRITEBYTECODE=1 /home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python -m pytest -q -s \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_policy_matrix_probe.py \
  --basetemp=_b23/m1/native-matrix-full --junitxml=_b23/m1/native-matrix-full.xml
```

Bridge cần được build theo lệnh ở mục trước; không launch hay tạo packet.

### Đối chứng token sai với gate C++

Từ base `fa37a6ae9a47f9794f328226a952df1d6358148f`, fixture policy giữ nguyên thông điệp Safety Python nhưng chuyển token `08…08` thay vì `07…07` sang bridge native; đây là fault injection tại ranh giới giả, không mô phỏng CDR/DDS. Gate từ chối admission sai, sau đó `ConsumeNext` báo `policy_admission_wait_expired`; không có B1 commit. Cleanup fixture gửi INHIBIT qua control giả; gate `Invalidate` xóa queue và giữ fault đầu. Sau đó thử lại admission với token đúng vẫn bị từ chối và `ConsumeNext` vẫn fault. Ba lịch normal, early, token sai **3 PASS**, XML SHA256 `79c25b8ddbd144208fa50deb1d97d378ffa7d673c662084ec6939bac8300d07e`.

**Correction:** helper trước yêu cầu `HasPendingPolicyStep() == false` sau mọi `Invalidate`. Đối chứng token sai cho thấy pending vẫn còn; `ReceiptGate::Fault` và `Invalidate` xóa queue nhưng không xóa `pending_policy_`. Helper đã bỏ giả định đó và vẫn kiểm fault/queue; riêng token sai kiểm pending còn tồn tại. Những lần matrix trước đã quan sát pending=0 trên 270 trace cụ thể, không suy đây là invariant của mọi cleanup. `backend_system.cpp` xử lý INHIBIT còn đóng policy và yêu cầu emergency zero, nhưng test này không chạy backend plugin hoặc chứng minh zero vật lý; không gọi đây là cleanup runtime PASS. Không sửa production, không thay contract.

### Application đã áp dụng nhưng status bị mất trong fixture

Từ base `cff95698519dcd34635a78396cf5c6c92f7ec506`, thêm đối chứng giữ `ReceiptGate` thật: gate đã trả `Applied` cho receipt POLICY, nhưng fixture bỏ trường application khỏi backend status trước khi chuyển sang ingress. Kiểm gate trace đúng POLICY key, không có application key tương ứng trong status fixture, không B1 commit; `policy_step` kết thúc `POLICY step missing facts before deadline: joined lifecycle freshness age expired`, và INHIBIT/cleanup vẫn qua giả lập như trên. Đây là fault injection tại status giả, không nói native không áp lệnh và không khẳng định mất DDS ở runtime. Bốn probe native cùng suite policy/replay **602 PASS**, XML SHA256 `b1b2e0d5c64ee32ce6d1a81a0ed8a9ee4047cb15a6b117422ee53a32af085ab1`; raw trace fixture nằm `_b23/m1/native-gate-missing-app-final`.

### Receipt POLICY lặp hoặc đổi nội dung tại gate C++

Từ base `efe0928e474c28601724a04e0ecc990243c55d93`, fixture đưa thêm vào C++ gate một receipt POLICY có cùng key: bản lặp nguyên nội dung được gate phân loại `Duplicate` sau một lần `Applied`, và lịch hoàn thành B1; bản thứ hai đổi `linear.x` bị gate fault `publication_key_content_conflict`, không B1 commit. Việc chèn xảy ra riêng tại bridge gate; ingress Python chỉ nhận một bản nên không kiểm duplicate DDS hay đường vận chuyển thật. Cleanup vẫn là fake control có gọi gate Invalidate. Sáu probe native cùng suite policy/replay **604 PASS**, XML SHA256 `8b4af0f4f5734849e54353623d9ec7ae00f6deaeac017329708445a1125ba063`; trace tại `_b23/m1/native-gate-replay-final`.

### Source sequence POLICY sai và receipt đến sau inhibit

Từ base `5c9d2131408a1d02f4976b31a2819084816d6161`, fixture giữ receipt do Final Python tạo nhưng tăng source sequence từ 1 lên 2 ở bản chuyển riêng tới C++ gate. Gate fault `policy_issuance_binding_mismatch`, không B1 commit. Sau fake INHIBIT gọi `Invalidate`, fixture thử đưa receipt hợp lệ đến muộn vào chính gate: `Enqueue` từ chối và giữ lỗi đầu. Đây là đối chứng C++ độc lập cho hai sự kiện trên đường giả, không kết luận về callback DDS, backend plugin, emergency zero hoặc receipt đến muộn ở runtime. Bảy probe native cùng suite policy/replay **605 PASS**, XML SHA256 `0f627924dec8d9719c2bd40e2b2509bf021b9856a16a58d6ea9ac96b50879bdb`; trace tại `_b23/m1/native-gate-seq-final`.

### Hủy sau native bind trước ACK giả

Từ base `6cf17e4e2b733d60fd7d16b5937c880859a88c92`, fixture early-bind cho gate C++ nhận `SetExpectedPolicyStep`, sau đó hủy task trước khi future ACK giả hoàn tất. Fake control gửi INHIBIT gọi gate `Invalidate` rồi mới hoàn tất future; ingress vẫn inhibited, không POLICY issuance/B1 commit, gate faulted/queue rỗng và pending vẫn còn. Thứ tự request < inhibit ≤ future completion được assert. RPC future/ACK, control cleanup và transport đều là model; không chứng minh xử lý RPC muộn trong native plugin hoặc emergency zero. Tám native probe cùng suite policy/replay **606 PASS**, XML SHA256 `fd099c01912c3a69f01e72010708620656643bffbf969b0860262242b807951c`.

### Zero bị thay trước early bind với gate C++

Từ base `148872d666e99b45080de969ef6301c4f036ed78`, fixture gọi Safety tick thật ngay giữa alignment và callback fence: closure trả `retry_alignment`, số request BIND chưa tăng. Sau retry gate C++ có bind; lịch kết thúc timeout vì lifecycle freshness, không B1 commit. Đây là một interleaving giả lập, không chứng minh nguyên nhân của các lượt runtime. Chín native probe cùng suite policy/replay **607 PASS**, XML SHA256 `51cb562c618f8972df3350e2a905c38bd8cbb5ec9d586342571f3bc2368f5ef9`. ACK/physics/transport và cleanup vẫn fixture.

### Biên thời gian trực tiếp ReceiptGate C++

Từ base `52f5caa8c31ec886561e566ccb02867b9556ee92`, kiểm gate đã anchor, queue rỗng: watchdog chưa hết tại 99.999.999 và 100.000.000 ns, hết tại 100.000.001 ns. Với POLICY post-barrier đã enqueue, pending bind nhưng chưa admission, gate chưa fault tại 39.999.999 ns và fault `policy_admission_wait_expired` tại 40.000.000 và 40.000.001 ns. Đây là biên thời gian chờ native admission của `ReceiptGate`, khác đối chứng 40 ms R02b phía Python nêu trước; test không có ROS/DDS/plugin và không thay ngưỡng. Tổng native probe cùng suite policy/replay **613 PASS**, XML SHA256 `e8dd0c08aeac00be26c50b0771611cd46100cdfa6f8de9f0664ad0dc14e7f566`.

### Một policy step non-R01a với gate C++

Từ base `82ff19ccd3af871cb8d7c4a4eddb0ccc6b12942c`, thử hai biến thể đặt `_r01a_smoke=False` trên policy fixture. Biến thể tương ứng đường `policy_step` dùng trong R08, action `(0,.4,0)` và artifact B2_SOAK, đi qua gate C++ Applied và B1 commit; không chạy `_run_b2_soak`, 30 seed hay motion coverage. Biến thể dùng đúng artifact `B2_GOAL_SETTLE_V1`, tạo pose/twist tại goal bằng fake Ground Truth và action zero: một step qua gate/B1 commit, command history zero nhưng chưa terminated; `verify_r09a_goal_settle` từ chối. Chưa chạy vòng nhiều step, reset hoặc chứng minh R09a goal settle. Các trạng thái physics, transport và ACK vẫn mô hình; không phải kết quả R08/R09a runtime.

Tổng probe native và suite policy/replay **615 PASS**, XML SHA256 `22dfeb135d4683f5c6da96e168526ae6eeabad2f8f1c833f02a5883a7fb3b3dd`. Chưa có đối chứng diagnostic on/off qua executor thật: fixture này không tạo executor/ROS graph nên bật cờ đơn thuần không chứng minh các probe hoạt động. Chưa có oracle độc lập cho phần lớn matrix 270.

### R09a goal settle qua nhiều policy step và gate C++

Từ base `7796ba24ed9cbd786cec092bc6a0939eb0a44b39`, mở rộng fixture B2_GOAL_SETTLE_V1: pose/twist giả tại goal, action zero mỗi step, lifecycle heartbeat 200 ms được giao cho ingress và callback lifecycle production của Final; Safety tick/physics/clock đều mô phỏng. Vòng production `policy_step` cho bốn transition zero, step 4 terminated GOAL và `verify_r09a_goal_settle` chấp nhận. Mỗi step có request BIND trước ACK giả, admission, receipt POLICY, gate C++ `Applied` và B1 commit; bốn ledger join theo step, UUID, receipt key và identity. Nhiều Final/backend publication trong cùng step được giữ, chỉ chọn key của B1 để join. Không khẳng định số bốn là yêu cầu contract.

Reset và observation0 vẫn dựng sẵn; physics/pose, delivery, RPC/ACK, writer acknowledgement và cleanup control là fixture. Không chạy case runtime R09a, native plugin hay xác minh reset thật; không dùng kết quả để kết luận acceptance. Mười native probe cùng suite policy/replay **616 PASS**, XML SHA256 `b13069ef931e689eeb780f4971772dab02c126fffd1dbea696923b5ad20d749e`. Log/trace fixture tại `_b23/m1/native-gate-r09-multi-final`.

### Đối chiếu hai mô hình 270 lịch

Đối chiếu hậu kiểm tên lịch: model alignment độc lập chọn 40/270, matrix policy + gate C++ commit 30/270; 30 lịch model alignment không chọn nhưng matrix commit, 40 lịch model alignment chọn nhưng matrix timeout, 200 lịch cùng không chọn/không commit. Không có lịch vừa được model alignment chọn vừa matrix commit. Đối chiếu này không chứng minh lỗi production: model alignment định nghĩa `final_offset` là độ lệch trực tiếp của stamp so với clock worker, không có Safety tick định kỳ hoặc DDS backlog; matrix policy dùng offset đó để trì hoãn callback Final một khoảng `10 + final_offset` ms và Final production ghi stamp từ clock ROS lúc publish. Hai clock/scheduler khác semantics, nên **không được dùng model 40/230 làm oracle cho matrix**. File đối chiếu `_b23/m1/oracle-model-comparison.json` chỉ dẫn xuất từ hai model; các kỳ vọng độc lập và tính khả thi thực cho phần lớn matrix vẫn UNKNOWN.

### Kiểm witness đã chọn bằng arithmetic độc lập

Từ base `e4a75248303eebdcd0548cb0268302853fd742d6`, matrix native gate bổ sung checker hậu kiểm cho `POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF`: tính độc lập stamp sau cutoff, stamp nằm 25–35 ms trước chu kỳ 100 ms, tuổi native steady trong [0,100] ms, và đối chiếu publisher/key/source sequence/stamp/receive với `Enqueue` C++ đã thành công. Test riêng làm hỏng cutoff, stamp, tuổi và xóa trace để xác nhận checker bác dữ liệu tương ứng. Chạy lại 30 lịch đã biết commit từ lượt trước và test checker: **31 PASS**, XML SHA256 `28169b478a6d8d200396d0d972dc5e37aa218a1db17ad9b471e1087006044c1e`. Đây là hậu kiểm witness đã được production chọn, dùng record do fixture tạo; không phải oracle dự báo commit, không chứng minh danh sách 30 lịch đầy đủ hay 240 timeout đúng. Chưa kiểm current Safety output và toàn bộ lý do loại trên trace này; tính khả thi DDS/physics thực vẫn UNKNOWN.

### Trace một timeout trong scheduler fixture

Từ base `2a2bf88fd83ad0cd2fba43a271f63240c1894fd1`, `M1_TRACE_TIMEOUT=1` ghi các mốc test-only trước Final, Enqueue gate, physics và trước `asyncio.sleep(0)` trong pause; mặc định tắt, không ghi vào production. Với lịch `mx_0_0_-10_0`, tick SAFE_STOP seq12 ở ROS 1.170 s/steady 2.170 s; Final đến và gate Enqueue ở steady 2.180000004 s khi ROS vẫn 1.170 s; scheduler fixture sau đó tăng ROS lên 1.180 s trước khi pause nhường coroutine. Tại mốc trước yield còn 20 ms tới cutoff, ngoài cửa sổ 25–35 ms. Test tái lập interleaving đó và vẫn timeout, **1 PASS**, XML SHA256 `3080ee3049f19f9296df8cc2ef7158a4e44123deabb2f34bcc799e34b4627761`; trace và log `_b23/m1/timeout-trace-final`. Ba test đại diện khi tắt trace cũng PASS.

Đây là thứ tự của scheduler ảo; `sleep(0)` chỉ nhường event loop, không đo latency hay tiên đoán thứ tự runtime. Dữ liệu làm rõ một witness, không chứng minh mọi witness của lịch đã bị loại, không chứng minh 240 timeout đúng hoặc xây oracle dự báo. Các giới hạn mô hình và feasibility ở trên vẫn áp dụng.

### Proxy candidate tại biên pause của một timeout

Từ base `dacbd4d4e9f45a61594ca1e175fbef49ce584b36`, thêm checker test-only duyệt trace `mx_0_0_-10_0`: dùng SAFE_STOP accepted gần nhất làm proxy output, và toàn bộ native ingress record có receive không sau mốc quan sát làm tập ứng viên. Với từng mốc trước yield, checker tính độc lập cutoff, source sequence, publisher, tuổi và hai cửa sổ 25–35 ms. Không có candidate trong **4.188 mốc pause** của trace; test synthetic positive và hai biến thể sai cutoff/clock bảo đảm checker có thể chọn và loại ứng viên. Hai test PASS, XML SHA256 `6fde2cb815825e7a7419df39bf27d0bd377f776f94a90bcb09cea64e389097df`.

Đây là proxy dựa output accepted, không chụp trực tiếp `adapter.last_output` tại mọi predicate, không chứng minh native watermark đã đọc hay direct check ngay sau forced tick. Tập record fixture và `sleep(0)` không mô phỏng DDS/scheduler thực. Do đó kết quả chỉ kiểm các mốc pause đã ghi của một lịch, không chứng minh trọn timeout hoặc kỳ vọng 240 lịch còn lại.

### Proxy timeout theo tám biến thể fixture

Từ base `d180e4a13e644b1431eca1daec40354a48a5be06`, chọn sau khảo sát tám lịch phase 0, Safety offset 0: delay 0 với Final offset 0/+10 ms, và delay 1/2 với Final offset −10/0/+10 ms. Chạy lại từng policy fixture + gate C++ với trace, cả tám timeout ở native bind window và proxy không tìm candidate tại các mốc pause đã ghi; mỗi lịch có 4.182–4.252 mốc, **8 PASS**, XML SHA256 `9d68dfbcf86cd73e239391a28f85d7aefa5286984d317ce06c08627f9b5554e2`. Kỳ vọng tám lịch được chọn sau khi đã thấy outcome trước; đây là hồi quy theo trace, không phải oracle độc lập dự báo. Proxy vẫn không bao phủ direct check sau forced tick, watermark tại mọi thời điểm hoặc DDS thực, không suy sang 232 timeout khác.

Lệnh sau khi build bridge và source ROS/prefix như mục bridge:

```bash
M1_BACKEND_SPLIT=1 M1_NATIVE_GATE=1 M1_TRACE_TIMEOUT=1 \
  PYTHONPATH="$PWD/ros2_ws/src/mecanum_nav_rl:$PWD/ros2_ws/src/mecanum_nav_bringup:$PYTHONPATH" \
  PYTHONDONTWRITEBYTECODE=1 /home/hazan/.venvs/b23-local-training-pydantic-2.10.6-py312/bin/python -m pytest -q -s \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_timeout_proxy_probe.py \
  --basetemp=_b23/m1/timeout-pause-group-final --junitxml=_b23/m1/timeout-pause-group-final.xml
```

### Identity và payload qua C ABI v2

Từ base `dbb9148ff904bd378a32d9a963b7f58ff6ce3e22`, C ABI test chuyển publisher/source instance, sequence, lifecycle, frame và đủ sáu thành phần twist từ receipt fixture sang `ReceiptGate` C++ thay vì điền hằng số. Receipt ROS không chứa session/config: hai giá trị này được truyền riêng bởi transport fixture. Bảy kiểm gate trực tiếp tiêm sai session, config, publisher, lifecycle, frame, source instance và twist ngoài mặt phẳng; gate fault đúng loại. Ba kiểm qua `policy_step` tiêm sai session/lifecycle/publisher riêng tại bridge, gate fault và không B1 commit. Injection không chứng minh ROS/DDS hoặc plugin xử lý input thật.

ABI được đánh version 2; helper từ chối binary thiếu/sai version trước khi gọi chữ ký mới. Đã thử binary ABI cũ thực: nhận lỗi yêu cầu build lại, không gọi ABI sai; test mock cũng PASS. Nguồn `receipt_gate.cpp` SHA256 `f5a38d61aae2a796be009fb9df8b8f187bdf17669e18cd20c1eb4ba5e995e60d`, bridge source SHA256 `b363362a48110b33b9d7c25841ee15558ca4fa5431bfd741a27c360a8f68d4a7`, binary v2 SHA256 `7401685b87f97b3e89738e6ad58d92d6c50096359fc450b52f90ca4756b160ce`. Probe native + suite policy/replay **627 PASS**, XML SHA256 `8e62ec36a441887ad4a69f6453825cf741cbad138dabfc2baf8908daada55281`; test ABI cũ riêng **1 PASS**, matrix đại diện **3 PASS**. Matrix 270 cũ dùng ABI v1 hằng số và chỉ chứng minh đúng identity fixture cố định; chưa chạy lại cả matrix với ABI v2.

Lệnh build riêng, không ghi đè binary/trace cũ:

```bash
g++ -std=c++17 -O2 -shared -fPIC -I ros2_ws/src/mecanum_sim_backend/include \
  ros2_ws/src/mecanum_sim_backend/src/receipt_gate.cpp \
  ros2_ws/src/mecanum_nav_rl/test/b23_m1_receipt_gate_bridge.cpp \
  -o _b23/m1/receipt-gate-identity-v2.so
# Thêm M1_GATE_LIBRARY="$PWD/_b23/m1/receipt-gate-identity-v2.so" vào các lệnh pytest ở trên.
```

### Sai config, transition và source instance POLICY tại gate

Từ base `ca40f97ebbd361a6ba0586c511b7ab04f4860e8e`, ba policy fixture độc lập sửa một field ở đường bridge tới C++ gate: config sai gây `session_or_config_mismatch`; transition ID sai và policy source instance sai đều gây `policy_issuance_binding_mismatch`. Ba lịch không B1 commit, cleanup vẫn là fixture; không suy hệ thống DDS hay plugin thật. Native probe cùng suite policy/replay **630 PASS**, XML SHA256 `f6f48b83da5494c24ffbc41231f2431a74f66c39764e49f04870804b72cf731d`.

### Mất receipt POLICY trên đường fixture tới gate

Từ base `63ff7019897c77d2cb0d39c02008e6c584b9e5ce`, bỏ receipt POLICY đầu khỏi đường giả tới gate C++ trong khi Python ingress vẫn nhận; khi receipt key kế tiếp đến gate, `ConsumeNext` fault `final_publication_sequence_gap` và không B1 commit. Test kiểm key bị bỏ thực sự không được Enqueue, key sau đã Enqueue và gate fault. Đây là fault injection của transport fixture, không chứng minh mất DDS hoặc hành vi plugin runtime. Native probe cùng suite policy/replay **631 PASS**, XML SHA256 `a02b98fb8fcb3a1328563d38cbdfd9223bd1addd4680b85cf3bfb08c08a020cc`.

### Oracle feasibility hẹp: một forced tick

Từ base `9acf227b15527141dfcc2decda0d231786653c5c`, một fixture riêng định nghĩa trước scheduler ảo: forced tick tại 30 ms trước cutoff, physics 10 ms, Final delay 0/10/20 ms, native delay 0/1/2 tick; Final cùng thời điểm physics được xử lý trước physics, và pause kết thúc sau physics. Không có periodic Safety tick hoặc DDS backlog. Kỳ vọng xác định **trước khi chạy**: chỉ tổng delay bằng 0 cho phép direct check gặp witness trong cửa sổ; tám trường hợp còn lại rời cửa sổ ở lần poll kế và timeout trong horizon fixture. Đối chiếu `align_policy_step_launch_window` production: **9/9 PASS**, XML SHA256 `6ec063292f6e7f22d2c8918118d9d58056d494681dbdba86ed03d9bb3fbc91e0`. Test phải thất bại nếu cả chín bị từ chối.

Đây chỉ chứng minh oracle trên một forced tick và horizon giả; không có C++ gate, BIND/application/B1 hoặc tick định kỳ. Không diễn giải 1/9 là tỉ lệ runtime và không dùng oracle này thay kỳ vọng độc lập của 270 lịch policy matrix.

| Đối chứng M1 | Đã kiểm offline | Còn thiếu |
|---|---|---|
| A: thiếu application | Gate C++ Applied nhưng fixture bỏ status; không B1 | Chứng minh mất application hoặc cleanup qua plugin/transport thật |
| B: ACK sau hủy | Gate C++ bind, fake inhibit trước fake future ACK; không POLICY/B1 | RPC/backend plugin và late completion thật |
| C: zero bị thay | Closure production retry trước BIND; fixture có gate C++ | Các interleaving runtime và receipt thực |
| D: writer chậm/đầy/lỗi | Producer fixture tiếp tục khi writer 0/5/25/100 ms; đã nối gate C++ và gọi `stop`/`close_context` production cho queue full/lỗi | RPC, context và transport vẫn giả; INHIBIT không được submit khi emit lỗi, không chứng minh cleanup native |
| E: trễ một physics tick | ACK/admission/receipt và application fixture đã nối gate C++; các biến thể E gần nhất join bốn sổ và kiểm full-stream selection | Scheduler, ACK và transport giả; không bao phủ mọi interleaving runtime |
| F: sai identity/token/sequence | Gate C++ fault sai session/config/lifecycle/publisher/source/UUID/token/sequence; duplicate và mất receipt | Transport CDR/DDS/native plugin; token sau mọi race thực |
| G: bốn ledger sai UUID/receipt/bỏ application | Checker test-only bác UUID/key/CDR sai và thiếu application; 30 lịch commit trong matrix kiểm thêm full-stream selection | Verifier campaign độc lập và dữ liệu runtime chưa xác minh; checker không thay acceptance |

Phân loại trên là trạng thái offline hiện tại; các đoạn trước bảng là lịch sử tại từng base. R08 hiện mới một policy step non-R01a, chưa soak 30 seed; R09a multi-step goal dùng reset/observation0, physics, transport và ACK giả; diagnostic on/off qua executor thật chưa tích hợp. M1 chưa đủ oracle 270 hay evidence để đóng.

### Queue đầy/lỗi writer với gate C++

Từ base `2fc297b5a2be7f983c62cf63176ece1f6896fc0e`, nối hai fixture queue đầy và lỗi writer vào `ReceiptGate` C++. Cả hai lỗi xảy ra trước BIND, không B1 commit. Trong cleanup giả, `io.stop` ghi lỗi inhibit vì evidence writer đã lỗi; control request INHIBIT không được gửi, chưa có inhibit ACK. Snapshot gate C++ lúc kết thúc fixture là `faulted=false`, `QueueEmpty=false`, `HasPendingPolicyStep=false`; trace cho thấy SAFE_STOP cuối đã enqueue. Không gọi đây là cleanup đạt hoặc trạng thái an toàn native. `close_context`, executor, RPC và physics vẫn stub/model; fixture không đợi native watchdog và không chứng minh cleanup plugin production. Probe native + suite policy fixture **69 PASS**, XML SHA256 `f80255814077b8408f73d4199b5c1a27656ebabc11d0edcff87edd08e4fa25a8`.

### Writer chậm với gate C++

Từ base `725ba553024bb45fe0ce25b93a90af623805e354`, nối bốn fixture writer giữ 0/5/25/100 ms vào gate C++: cả bốn đi đến cùng transition ID và receipt key của B1, gate trả Applied và bốn ledger được checker fixture join. Thời gian giữ đo theo clock fixture lần lượt 0/20/30/100 ms, do scheduler tiến theo physics; có 0/4/18/87 producer events trong lúc giữ. Ở 100 ms quyết định xảy ra trước release, các lịch còn lại sau release. Đây là writer/clock model và fixture đã mô phỏng, không là đo ROS latency hay khẳng định mọi scheduler. Hai lỗi queue đầy/writer lỗi vẫn giữ kết quả cleanup chưa đạt ở mục trước. Probe native + suite policy fixture **73 PASS**, XML SHA256 `7b7ea2c50d92ddc3ec62f73a563122f582f22eb0643edaa2739021b140224931`.

### Queue-holder subprobe và production ledger helpers

Từ base `1ffb14efa7d99cd27816027426df24091d98cf7b`, chạy cùng policy fixture + gate C++ với `QueuedRunEvidence` và `BoundedQueueHolderProbe` tắt/bật. Cả hai B1 commit; projection identity/transition/receipt key của bốn ledger giống nhau. Bản bật có 183 probe record, 0 drop, 0 metadata error và được đọc sau khi writer đóng. Đây chỉ là **subprobe queue-holder** trong fixture; không cài ROS executor, không mở toàn bộ `oracle_lock_attribution` và không so chi phí hay kết luận diagnostic on/off của runtime.

Production `_soak_ledger_counts` đếm số record/UUID duy nhất: đổi UUID ở bản sao ledger issue của fixture vẫn giữ counts, trong khi checker fixture join bốn sổ bác bản sửa. Điều này giới hạn **helper đếm**, không kết luận full verifier production chấp nhận ledger sai. Gọi production `_r08_motion_coverage` trên fixture một episode bị từ chối đúng vì thiếu 30 episode, nên chưa thể xem là verifier R08 PASS. Probe pair + native/policy regression **74 PASS**, XML SHA256 `78b1bd271685dec0f3627a07e4211aaa60d60c96f4ec4ab92b9041760c9da0ea`.

### Snapshot direct-check của một timeout

Từ base `7d7ef92d9f9e9149f1181c86c22f91a4b5b14fe3`, bật riêng `M1_TRACE_DIRECT=1` trong matrix fixture: wrapper test-only chụp `adapter.last_output`, đồng hồ và các native key cùng source sequence tại `io.ros_now` và sau `read_native_input_watermark`; không sửa production, không thêm sleep. Trace bounded 16.384 record, báo drop. Với `mx_0_0_-10_0`, có 4.648 snapshot (4.207 `ros`, 441 `native_after`), 0 drop. Checker tính độc lập các điều kiện **cần** về output zero/identity, source key, stamp, cutoff/window và receive age; không có direct candidate ở các snapshot này, kể cả snapshot ngay sau forced tick. Synthetic positive và thay cutoff/source bị bác; **2 PASS**, XML SHA256 `a527a50130ef2fecee29b42ea62fefeee90b7b6357659653528589adf74cb28c`; trace tắt, ba test đại diện PASS.

Snapshot đến từ fixture và có thể làm thay đổi chi phí CPU, dù virtual clock không đổi; chúng không phải đo scheduler runtime. Checker chỉ xét direct seam và điều kiện cần, chưa xét toàn bộ receipt-history fallback hay chứng minh feasibility/timeout của lịch này và 239 lịch còn lại. Không coi đây là oracle dự báo 270.

### Snapshot receipt history của một timeout

Từ base `4e0acbcd5013a23b14e26ca5f6a93f2fc2c3eaac`, bật `M1_TRACE_DIRECT=1 M1_TRACE_HISTORY=1`: wrapper test-only chụp receipt history trả bởi `ingress_receipt_snapshot` production và lại chụp sau native watermark read, gắn Safety output hiện tại. Checker độc lập xét các điều kiện cần identity/zero, receipt key, cutoff/window và native receive age, với dữ liệu snapshot. Ở `mx_0_0_-10_0` có 4.620 snapshot (4.180 history, 440 native-after), 0 drop, không candidate thỏa điều kiện cần; synthetic positive và sai cutoff/native bị bác. Hai test **PASS**, XML SHA256 `dcf9a1a1d1c2026b62cb6c67d72e09669d2aabb929f342dbfbf8c212486fee2e`; trace tắt, ba test đại diện PASS.

Wrapper chỉ dùng trong fixture, có thêm chi phí CPU và chỉ quan sát các snapshot đã chụp, không đo runtime. Checker chưa kiểm đầy đủ publication join, health hay mọi sự kiện đồng thời; điều kiện cần là tập rộng hơn acceptance. Không dùng kết quả một lịch để dự báo 240 timeout hay kết luận feasibility của 270 lịch.

### Correction causal native ingress trong matrix

Từ base `e00bdbe7a3ca53cc7d29adcb21e47374921642ff`, phát hiện matrix native ghi SAFE_STOP native ingress ngay khi Final fixture phát, trong khi C++ gate chỉ `Enqueue` ở lượt pause sau. Ví dụ lịch `mx_0_0_-10_-10` cũ row ghi steady 2.170000000 s nhưng gate Enqueue ở 2.170000001 s. Không được dùng row đó như bằng chứng native đã nhận trước khi enqueue. Đã chuyển việc ghi row sau `Enqueue` C++ thành công, dùng đúng timestamp enqueue; helper trace thêm publisher/stamp. Checker test-only buộc mọi SAFE_STOP native row có enqueue thành công cùng key/publisher/source/stamp trước hoặc cùng receive timestamp; synthetic old ordering và thiếu enqueue bị bác. Đây là thứ tự fixture, không chứng minh runtime.

Hai lịch focused cùng test checker **3 PASS**; lịch commit vẫn commit nhưng witness key đổi 11→12, enqueue và receive đều 2.170000001 s; lịch timeout vẫn timeout. Hai native probe policy riêng **2 PASS**. XML SHA256 tương ứng `486334feb4f5ca98dab13c59003c2b058d8f26d4878f200bcfd750b56a05d240` và `6af8400b95131c8b6c034119d02935ea58d5ea65635fffaea6f3f0f25ca7e737`. Matrix 270 và các phân tích hậu kiểm dựa row cũ ở trên được supersede; chưa có số mới ở mốc này, tiếp tục chạy lại sau Audit.

### Chạy lại matrix sau correction causal

Tại source `0639e22414b9e44313277068cf1adc9f80dd9461`, ABI v2, split scheduler và trace mở rộng tắt: **277 PASS**, gồm 270 lịch và bảy kiểm invariant; 30 commit, 240 timeout native bind window. Kiểm từng run: **28.867/28.867** SAFE_STOP native ingress row có gate Enqueue thành công cùng publisher/key/source/stamp trước hoặc cùng receive timestamp; cả 270 fixture Invalidate ghi faulted/queue rỗng/không pending. Native gate là C++ thật nhưng transport, ACK, physics, reset/observation0 và rejection đến sau inhibit vẫn mô hình.

Tập tên 240 timeout trùng lượt cũ, nhưng trong 30 witness thành công, 15 key và cả 30 receive timestamp khác lượt cũ; không coi trace hai lượt tương đương. XML SHA256 `fc789621f481fde8c3c699bb54ea28f7fc76526fc790bd2c4b94651117130068`, log SHA256 `6338c008259325e5c4a460a55f2536fa092e0abe13ca86646317874c5bdd7d52`; dữ liệu `_b23/m1/native-causal-matrix`. Whitelist và các directed expectation vẫn không là oracle độc lập cho toàn matrix; tính khả thi thực, runtime và acceptance UNKNOWN. Các phân tích snapshot/proxy matrix cũ vẫn superseded, chưa chạy lại theo timeline sửa.

### Trace một timeout sau correction causal

Tại source `8033efdd806d39464f265b19bde129a67b0c0598`, chạy lại `mx_0_0_-10_0` với ABI v2 và cả ba trace fixture sau khi native row được ghi sau gate Enqueue. Kết quả: **4 PASS** gồm lịch và ba kiểm synthetic; 4.648 snapshot direct, 4.620 history, đều 0 drop và không candidate theo checker điều kiện cần; có 4.188 mốc pause. Seq12 Enqueue ở steady 2.180000004 s/ROS 1.170 s, physics cùng pause tiến ROS 1.180 s trước yield. XML SHA256 `ba7981e0983385f52a8e056e8556f20dc46ea5413cfe0077707fb6dca3e1f530`; trace `_b23/m1/native-causal-trace-one`.

Đây thay số trace **một lịch** tương ứng đã supersede. Checker chỉ hậu kiểm snapshot fixture, chưa phải oracle dự báo, chưa bao phủ mọi concurrent event hay 239 timeout còn lại; không suy runtime/DDS.

### Receipt Python trễ một tick, C++ gate nhận trước

Từ base `e7f4f4272231da03162224c84e4143ee8c086a24`, fixture đưa POLICY receipt vào C++ gate ngay khi Final phát, nhưng trì hoãn giao bản receipt cho Python ingress 10.000.001 ns. Gate sau đó trả Applied cùng key; `policy_step` kết thúc timeout do joined lifecycle freshness và không B1 commit. Test kiểm thứ tự Enqueue, callback trễ và gate Applied, với cleanup fixture như trước. Đây là vận chuyển giả, không chứng minh DDS hay độ trễ thực. Native probe + policy fixture **74 PASS**, XML SHA256 `d438529c7fac2156b520dcd6d5f89aa58abc52806a1e817ff1aa4efb5e992045`.

### ACK trễ một physics tick với producer tiếp tục

Từ base `e9344a7ad280af26186b85fb190f939c2ba1da2b`, dùng matrix causal + gate C++ với cùng lịch `mx_0_0_-10_-10`, chỉ đổi delay RPC/ACK giả từ một sang hai physics tick qua `M1_ACK_DELAY_TICKS` (mặc định 1). Request→ACK lần lượt đúng 10 và 20 ms theo clock fixture; ở lượt 20 ms có Physics pair giữa request và ACK, chứng minh producer fixture tiếp tục thay vì bị dừng. Cả hai B1 commit cùng transition ID và receipt key, bốn ledger được checker fixture đối chiếu. Gate bind tại thời điểm fake service xử lý, ACK/RPC/physics/transport không phải runtime. Đây là một cặp lịch, không suy tất cả phase hay đổi oracle 270. Pair và ba kiểm matrix đại diện **4 PASS**, XML SHA256 `cebf9f1c0725d7644bdd6d318c8e414c3aa830299f9408d0dc388a67bb74805d`.

### Production R08 motion verifier với ledger tổng hợp

Từ base `c060e5a1a2a11ad869ecbb48d746fed6f2d04d1a`, dùng fixture synthetic có sẵn của `test_b23_runner.py`: 30 episode identity, 1.000 issuance, sáu receipt/application và sáu cửa sổ Physics. Gọi `_r08_motion_coverage` production: baseline nhận đủ sáu nhóm motion; từng fault riêng đổi UUID issue, đổi final receipt key metadata, đổi UUID application, tráo applied receipt key **trong status CDR**, hoặc bỏ application làm verifier báo thiếu motion. Đổi riêng hai `publish_sequence` metadata của application trong khi status CDR giữ nguyên vẫn được nhận: hàm này dùng key từ status CDR, nên đây không phải tráo receipt thực và không tự kết luận lỗi verifier.

Bảy test **PASS**, XML SHA256 `f408445c7eff12318b4306339be6087713182ccae38ac7f935bb6d865ee7960f`. Fixture tổng hợp không được tạo bởi policy runtime; hàm này kiểm ba ledger issue/final/application cùng Physics, không đọc sổ B1 và không phải full packet verifier. Không suy R08 runtime hay nghiệm thu bốn ledger.

### Native admission trễ một tick

Từ base `fa52e4de0662da81bbfc944b47c990c5777ddeba`, Safety Python nhận input ngay nhưng transport fixture giao input đến `ReceiptGate::RecordPolicyAdmission` sau ít nhất 10 ms virtual; gate và bốn ledger đi đến POLICY/B1 commit. Input còn treo sau fake INHIBIT được thử gọi gate và bị từ chối. Đây kiểm một lịch với physics/transport/control giả, không khẳng định độ trễ hay late callback DDS/native plugin. Native probe + policy fixture **75 PASS**, XML SHA256 `f93ec5cb44b33af181fe6678a35c7977ec5e1933bc7caadc77723bef90f98200`.

### Điều kiện cần lattice cho 270 lịch ảo

Từ base `42837e52e136a8a4e09f2c338c3538d9a88b8906`, bổ sung model arithmetic riêng, không gọi helper production: ROS stamp của fixture nằm trên lưới physics 10 ms; với phase 0,10,…,90 ms, residue duy nhất trong cửa sổ 65–75 ms sau cutoff là 70 ms. Theo thứ tự scheduler fixture, Final delay dương hoặc native delay dương đưa lần poll tiếp qua ít nhất một physics 10 ms; tập ứng viên cho phép rộng hơn thực tế vì bỏ qua Safety current output, identity, health và publication join. Model phân loại **240 IMPOSSIBLE theo điều kiện cần** và **30 POSSIBLE**, không khẳng định 30 sẽ bind hay commit. Một phép thử phase 5 ms cho thấy delay dương vẫn có thể theo lattice, tránh khái quát 30/240 ra phase khác.

Chạy lại 270 lịch causal với C++ gate: **278 PASS** gồm 270 lịch và tám invariant; không có marker `POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF` ở 240 lịch mà model phân loại IMPOSSIBLE; 30 POSSIBLE quan sát commit, nhưng không dùng kết quả đó làm kỳ vọng đảm bảo. XML SHA256 `8a046a1877518c41becd6789c6806787cd3b898e032cc7949368a79ec1020d38`, log SHA256 `13961b3a1390bd7870d6af4749d525787366c98df2a3ada8e065c4cda4a885ad`, dữ liệu `_b23/m1/native-lattice-matrix`.

Model được thiết kế **sau khi đã xem các lượt trước**, theo giả định clock và thứ tự callback cụ thể của fixture. Assertion quan sát marker production, không chứng minh không có lựa chọn nội bộ trước marker khi callback thất bại; không phải oracle liveness/feasibility độc lập đầy đủ của 270 lịch, không đại diện DDS, scheduler hay runtime thực. M1 chưa đóng.

### Holdout phase cho điều kiện cần lattice

Từ base `fca99c8c713ad1fd4d2d762ce0675249ea5f9e70`, chọn trước chín lịch phase 2/12/22 ms chưa có trong tập 270 gốc, mỗi phase với `(native delay, Final offset)` là `(0,−10)`, `(0,0)`, `(1,−10)` ms/tick; Safety offset 0. Model lattice phân loại trước ba POSSIBLE và sáu IMPOSSIBLE. Chạy policy fixture causal + gate C++: sáu IMPOSSIBLE không phát marker alignment như dự đoán; ba POSSIBLE chỉ một B1 commit, hai timeout do selected receipt thiếu native application tại cutoff. **9 PASS**, XML SHA256 `ece4c5d42223633faedc29eb10a5b88737d6cde1d8687e644241fed4ec22f7f5`.

Đây là holdout nhỏ cho điều kiện **cần**, không chứng minh POSSIBLE đủ cho B1 và không là oracle liveness đầy đủ cho 270 lịch gốc. Phase holdout, clock, RPC, physics và transport là fixture; không suy feasibility DDS/runtime.

### Thiếu iteration tại exact join với gate C++

Từ base `c74662ddde60cd191306e52104c297ab0193e7bf`, fixture bỏ một physics iteration trong backend status sau B1 begin; ingress production fault đầu `physics iteration missing or gap at exact oracle/status join`, không B1 commit. Fake cleanup INHIBIT gọi gate C++ `Invalidate`: gate faulted/queue rỗng nhưng pending policy còn giữ. Đây là status/physics fault injection, không phải native plugin hay cleanup runtime. Native probe + policy fixture **76 PASS**, XML SHA256 `0ddf405795974b68a326d7596716dd1772440a23444cfff224f2f0a36d2bf32a`. Scan/noisy/contact xuyên gate chưa được kiểm ở đối chứng này.

### Contact và contact-source health qua fixture policy

Từ base `3c048c0b2051f2512fb79915d9e3417bc1ee2e8c`, hai lịch độc lập thay đúng một status sau B1 begin: một status `contact_source_healthy=false`, hoặc một status `contact_active=true`. Cả hai được tạo bởi producer giả; test kiểm status unhealthy được serialize và Safety phát rejection `BACKEND_CONTACT_UNHEALTHY` sau đó, hoặc Physics pair đúng iteration ghi contact active. Cả hai fixture gặp lỗi đầu `exact POLICY receipt or pinned publisher cutoff evidence: deadline expired`, không B1 commit; fake INHIBIT gọi gate C++ và ghi faulted/empty/no pending. Không quy timeout chắc chắn cho contact, không kết luận collision/termination hoặc contact source runtime; status và transport vẫn là fixture. Native probe + policy fixture **78 PASS**, XML SHA256 `6f19983bea07495092e48b6cb16710a1c082994dde6179252c245448ec2ce516`.

### Thiếu scan và timestamp noisy lệch trong fixture policy

Từ base `ecb587956c83c7f1b500b391a449a8c31c5dcbdf`, hai lịch độc lập dùng production `policy_step` và gate C++ với transport, clock, physics và cleanup giả. Lịch đầu ngừng giao scan mới sau B1 begin: gate đã trả Applied cho POLICY receipt, nhưng B1 không commit; lỗi đầu là `POLICY step missing facts before deadline: None`. Test xác nhận các scan bị giữ không vào ingress; lỗi không xác định riêng nguyên nhân timeout. Lịch thứ hai sửa đúng một timestamp trong kết quả noise fixture thêm 1 ns sau B1 begin: lỗi đầu `future timestamps are invalid`, không B1 commit; fake INHIBIT gọi gate `Invalidate`, gate faulted và queue rỗng nhưng pending policy còn giữ. Đây không phải bằng chứng DDS, sensor hoặc cleanup runtime.

Native probe và policy fixture: **80 PASS**, 0 lỗi/bỏ qua, 24,141 s; XML `_b23/m1/native-gate-scan-noisy-final.xml`, SHA256 `090afffa0beb6dc23d79ab2d525d9b2b196dac9bff61295f4708a048c73007e7`. Không thay đổi production, chưa hoàn tất oracle độc lập cho 270 lịch.

### Lookup receipt R02 trên publication ledger của fixture

Từ base `8cd154da8166a087b1fe2b51a63669fc1279277e`, một lượt policy fixture commit qua gate C++; sao chép publication ledger vào thư mục test và dựng marker held giả cùng receipt key. Production `r02_held_policy_receipt_from_ledger` đọc lại đúng receipt. Bốn mutation độc lập trên bản sao bị bác: UUID metadata sai, UUID bên trong receipt CDR sai, record trùng và key marker không tồn tại. Ledger gốc của fixture không đổi. Native probe + policy fixture **81 PASS**, 24,49 s; XML `_b23/m1/r02-ledger-regression.xml`, SHA256 `75281e09da8180085f2849f106c3fc306f1d784422c649ee92ebf40b165940b8`. Hai lần focused đầu lỗi thiết lập fixture và được giữ riêng; focused sau sửa PASS. Marker held, transport và backend vẫn giả; đây là lookup một publication ledger, không phải verifier bốn ledger hoặc R02 runtime.

### Điều kiện cần cho mapping native-first

Từ base `f20d2a4edafbca9fdac5d6eaaa7e517972a37f5b`, một fixture forced tick dựng direct native witness; trước chạy định nghĩa kỳ vọng callback trả receipt có đủ bốn trường publisher, final sequence, source sequence và stamp khớp mới qua mapping. Gọi production `align_policy_step_launch_window`: receipt đúng đi tới điểm chờ application; thiếu receipt hoặc đổi từng trường bị bác, không phát marker aligned. Callback, receipt và application wait là fixture; chưa gọi fence/BIND thật, chưa chứng minh tuổi, lifecycle hoặc commit từ mapping này. Probe cùng test direct hiện có **15 PASS**, XML `_b23/m1/direct-receipt-mapping-v3.xml`, SHA256 `4402821384be66dc2eb9b3db85a7aad9a3af03a811768298487086cd40a1d6b7`. Hai XML trước giữ lỗi fixture setup. Đây là một điều kiện cần có expectation định trước, chưa phải oracle đủ cho 30 lịch POSSIBLE hoặc 270 lịch.

### Một lịch direct native qua fence production

Từ base `a8e69a1e6f64f5ac6e245a51b4c42345f6925561`, một lịch policy fixture được cấu hình R01a early bind. Wrapper chỉ quan sát direct witness trước callback fence của `policy_step`, rồi so final sequence, source sequence và stamp của receipt callback trả về với witness; test yêu cầu chúng trùng trước khi tiếp tục. Lịch đi qua BIND, C++ gate Applied và B1 commit, bốn ledger qua checker fixture. Native/policy regression **82 PASS**, 24,99 s, XML `_b23/m1/direct-fence-real-regression.xml`, SHA256 `7fb0cb5ede1b04660a6754383f1420a9c884678e1c5ae2396e6259f2b2681cd7`. Hai focused đầu lỗi setup fixture được giữ riêng. Callback/fence là production; observation0, RPC/ACK, transport, physics và cleanup là fixture. Một lịch này chưa xác lập oracle cho 30 POSSIBLE hay feasibility runtime.

Đối chứng zero bị thay đã có nay kiểm thêm witness đầu thực sự đi đường direct native không có ROS receipt tại callback. Với Safety tick xen vào trước fence, closure production trả retry và chưa gửi BIND; fixture sau retry timeout, không B1 commit. Focused **1 PASS**, XML `_b23/m1/direct-fence-superseded.xml` SHA256 `70166d3c0ff307125ddc2e5aa91126bb5b6b457ded0e1fa7303adb83020ead47`. Tick xen kẽ và transport là fixture; không suy lỗi các lượt runtime hoặc dự báo 30 lịch.

Trên lịch direct thành công, test tiếp tục kiểm **trong callback fence**: native receive không sau request, và từ khi callback bắt đầu tới khi trả số request cùng bind C++ thành công mỗi loại tăng đúng một. Focused **1 PASS**, XML `_b23/m1/direct-fence-causal.xml` SHA256 `2c7c816b3122044f3d463ea81e31baaf73f41cb5ba19f8b9caf392c1c0de213a`. Đây là thứ tự của một lịch fixture, không chứng minh thời gian ROS/DDS thật.

Lịch đó còn cho thấy callback production gán trực tiếp `aligned['receipt']` cùng object `selected_receipt` trước khi trả; focused **1 PASS**, XML `_b23/m1/direct-fence-mutates-aligned.xml` SHA256 `2e1129aceae2aeb0e54627326d8c49b459136c3048846080673a3e50b9505572`. Vì vậy kiểm mapping ở subset callback giả phía trên chỉ áp dụng khi callback để `aligned['receipt']` là `None`, không mô tả chính xác đường fence thật này. Một phép thử sửa riêng giá trị callback trả về đã thất bại vì fixture tiếp tục tới watchdog; XML cũ được giữ, không dùng làm kết luận lỗi mapping. Model đủ cho 30 lịch vẫn cần mô tả phép gán trong callback và mọi recheck liên quan.

### Dự báo hình học trước callback cho 270 lịch fixture

Từ base `4916e99a74218d7c8283757680489528bb01df8b`, model riêng `b23_m1_geometry_oracle.py` tính **trước** `policy_step` trên từng lịch với giả định physics 10 ms, scan 100 ms, Final/native delay và thứ tự xử lý của scheduler fixture: 240 `NO_GEOMETRY`, 30 `UNKNOWN`. Test opt-in `M1_GEOMETRY_ORACLE=1` bọc trực tiếp callback `after_native_ingress` và báo lỗi nếu có callback ở lịch `NO_GEOMETRY`, không dùng marker để suy callback. C++ gate và scheduler split: **271 PASS**, gồm 270 lịch và test phân loại; XML `_b23/m1/geometry-callback-matrix.xml`, SHA256 `7e0043af4294abd45161ce5e9dea0ff73cfbcf4b0347257c3c3e7c6681f99a77`; dữ liệu fixture 251.396.096 B. Mẫu phase 0 chạy riêng **28 PASS**, XML SHA256 `bec0198747070aada4423bf03d9e6f42c07ae3ebc6eb2469718835c842a03be3`.

Đây là kiểm điều kiện cần tại chính seam callback, mạnh hơn kiểm thiếu marker; nó không suy BIND, timeout hay commit. Model dựa trên scheduler và thông tin đã quan sát ở các lượt trước, không là oracle liveness độc lập; 30 lịch `UNKNOWN` chưa có expectation kết quả, không suy feasibility DDS/runtime. M1 chưa đóng.

Tại base `0fbe51e191010de7f112dbb79b201c2a2a0c8f19`, mở rộng dự báo trước riêng nhánh R01a early bind: nếu model hình học trả `NO_GEOMETRY`, theo control flow callback là đường bắt đầu BIND nên dự báo `NO_BIND_NO_B1`; 30 lịch còn lại vẫn `UNKNOWN`, không ép kết quả. Test opt-in kiểm trực tiếp callback, sự vắng mặt `CONTROL_REQUEST` BIND và ledger B1; không dự báo loại lỗi đầu hay timeout. Với C++ gate và split scheduler, **271 PASS**, gồm 270 lịch và test phân loại, XML `_b23/m1/no-bind-outcome-matrix.xml` SHA256 `1f80d46cd6b12fed46240df3d9dfb3f940e00bb908911a3e779f88498ee02e88`; basetemp 251.392.000 B. Đây vẫn phụ thuộc model hình học được xây sau dữ liệu trước, thứ tự fixture và đường early bind cụ thể; không phải oracle liveness độc lập hay chứng minh feasibility runtime.

### Bảng dự báo cố định 270 lịch

**Lịch sử:** bảng v1 giữ lỗi đầu `UNKNOWN` cho 240 lịch; code tại mốc sau đã chuyển sang bảng v2 bên dưới, nên muốn tái chạy v1 cần source đúng base của v1.

Từ base `75dbc0c40fd04007da146290f3b9c9eb5dfd9126`, `b23_m1_fixed_plan_probe.py --emit-plan _b23/m1/fixed-plan-270.json` lập bảng 270 dòng **trước** policy fixture, SHA256 `63a8a6ee28d4a86c1058f4defff4ac211f0a5f642db7913aa7a8c032f8e7fce6` trước và sau chạy. Mỗi dòng lưu trục lịch, giả định, cause và expected, lỗi đầu (`UNKNOWN` cho 240 no-bind; `NONE` cho 30 commit), cleanup fixture và yêu cầu ledger; 30 dòng commit còn có plan receipt/application/cutoff. Test đọc byte bảng và đối chiếu model trước mỗi phiên: **270 PASS**, XML `_b23/m1/fixed-plan-matrix.xml` SHA256 `64da873b5b5dcd54c93dacceeb8cca28bcdb6df4e4bcefb1c3447d9f26045459`.

240 lịch kiểm không BIND/B1 và cleanup giả `Invalidate` qua gate C++ faulted/queue rỗng/không pending. 30 lịch kiểm selector plan, exact key gate Applied, B1 và join bốn ledger bằng checker fixture; cũng kiểm cleanup giả. ACK, physics, transport, observation0 và cleanup orchestration vẫn model; whitelist lỗi hiện hữu của matrix tiếp tục áp dụng. Bảng là dự báo tính trước **phiên kiểm này**, nhưng công thức xây sau khi biết lịch sử 270, chỉ được kiểm thêm trên một số holdout. Nó chưa là oracle liveness độc lập, không chứng minh plugin/cleanup runtime hay acceptance; M1 chưa đóng.

Tại base `a3eabddefa4ffdd4c9650d5b63d411a3f03c63fe`, bảng v2 dự báo trước lỗi đầu alignment `TimeoutError ... deadline expired` cho 240 lịch dựa thêm giả định clock tiến, Safety khỏe/chu kỳ 20 ms, không fault/overflow và watchdog native 100 ms không hết; 30 plan selector/commit giữ nguyên. Bảng `_b23/m1/fixed-plan-timeout-v2-270.json` SHA256 `bba31a1cd72e23f861f60af633b55fb808447df487fac49e3a726a075a05519e` lập trước và không đổi sau phiên. Cả **270 PASS**, gồm so lỗi đầu nguyên văn, gap native ≤100 ms, no BIND/B1 hoặc selector/key/ledger và fixture cleanup; XML `_b23/m1/fixed-timeout-v2-matrix.xml` SHA256 `b199610568ad745a7847ab38065360a65712f7d8669cf10e470b01a211cfd7db`. Model lỗi đầu dựng sau quan sát lưới cũ, được thử thêm trên holdout 72 lịch; không là oracle độc lập lịch sử, không bảo đảm liveness nếu giả định đổi và không là bằng chứng ROS/DDS/runtime.

Tại base `0c6c575dcef8589f612903d12c454fc35358f5ed`, holdout phase mới 3/13/23 × ba Safety offset, native trễ một tick và Final trễ 20 ms, được model hình học dự báo trước là không callback/BIND/B1. **9 PASS**: test kiểm callback production, `CONTROL_REQUEST`, B1 ledger, gate không bind và fixture `Invalidate` faulted/queue rỗng/không pending. XML `_b23/m1/no-bind-unseen-holdout.xml` SHA256 `f069874a7429af36d46da3004415154e4e80670a85c919471eae8159de57ed45`. Đây là holdout ngoài lưới gốc với giả định scheduler fixture; không dự báo lỗi đầu, không chứng minh 240 lịch có oracle độc lập đầy đủ hay DDS/runtime.

Từ base `4e59afc3b003654d1c5cc9b1cd4799f19ab5b5f6`, mở rộng cùng ba phase và Safety offset sang cả tám tổ hợp native/Final có ít nhất một delay dương: dự báo trước `NO_BIND_NO_B1`; **72 PASS**, gồm chín lịch cũ và 63 lịch mới. Test tiếp tục kiểm callback, CONTROL_REQUEST, gate và B1/cleanup fixture; không ép loại lỗi đầu. XML `_b23/m1/no-bind-delay-holdout-final.xml` SHA256 `4cef98d1c875e13f72268876a4db16b3e823f00cb31e20ed9a0d07039f6ef7aa`, basetemp 73.551.872 B. Holdout theo scheduler fixture, không suy DDS hoặc thay oracle liveness độc lập.

Từ base `9d200920d3b4cabac932f1eae2820dd47d7cdbdc`, pilot dự báo **trước chạy** lỗi đầu alignment `TimeoutError ... deadline expired` cho phase mới 33/43/53, Safety offset 0, native một tick và Final 20 ms. Giả định fixture: không geometry hợp lệ, clock pause luôn tiến, Safety khỏe phát chu kỳ 20 ms, không fault/overflow và native watchdog 100 ms không hết. **3 PASS**, lỗi đầu đúng, không callback/BIND/B1; khoảng cách native receipt lớn nhất mỗi lịch là 20.000.002 ns, gate fixture được Invalidate. XML `_b23/m1/timeout-liveness-holdout.xml` SHA256 `e0813020cdba7f625e684409d77842d4ef9eda5f5f3afe86ede0f734349a4a58`, log SHA256 `aacb90062fcdbe5390656974e561f9839a26edecc9a518a51104b8be67f9a1ae`. Ba holdout chỉ kiểm giả định và dự báo có điều kiện của scheduler ảo, không chứng minh 240 lỗi đầu hay scheduling ROS thật.

Tại base `342f20f9fcf7cb9e10018c4035a0cd94c9af2b6a`, mở rộng dự báo timeout có cùng giả định sang phase 33/43/53 × ba Safety offset × tám tổ hợp delay dương: **72 PASS**, gồm ba lịch pilot và 69 lịch mới. Tất cả lỗi đầu đúng phase, không callback/BIND/B1; khoảng cách native receipt lớn nhất trên mỗi lịch nằm trong 20.000.000–20.000.004 ns, gate fixture được Invalidate. XML `_b23/m1/timeout-liveness-expanded.xml` SHA256 `1acb3b11e3734ab3f95b5e106e904a81f66a4ce693fcab185aed282720eb188a`, log SHA256 `a6b846a98df0d825151fe838c149edb342ddae0223f6192e08a837442b5b6848`. Holdout củng cố giả thuyết scheduler ảo, không loại trừ các lỗi khác khi giả định không đạt và không phải bằng chứng ROS/DDS thực.

Tại base `7ec056cd247f5d3d4266e9d1c1585cef59f838b4`, probe riêng đăng ký trước giả thuyết mạnh hơn rằng geometry cho phép stamp 65/current 75 ms sẽ đủ tới callback với phase 5/15/25, Safety 0, native trễ một tick và Final tức thời. **Giả thuyết bị bác:** phase 5 và 25 tới callback, phase 15 không tới và timeout; probe tường minh **2 PASS, 1 FAIL**, không xfail và không được suite mặc định tự thu. Timeout phase 15 báo 242.426 rejection `superseded_safety_output` và 779 `native_ingress_missing`; các bộ đếm không xác định riêng nguyên nhân. XML `_b23/m1/geometry-edge-hypothesis.xml` SHA256 `1b4311b9d78e20ca32ce14a59dc59939016d49d4e61a6fde1eacbbd58402ab5f`. Geometry là điều kiện cần, không đủ để suy callback; transport/scheduler vẫn là fixture.

Tại base `9fe0ef0dcdcb7f0418d38bfefd574567abc421ca`, probe bounded chụp một snapshot sau đọc native ở ROS 1,175 s/steady 2,175 s: phase 15 current Safety source seq11, native có seq9/10 và chưa có seq11; phase 5 current seq11 và native có seq10/11; phase 25 current seq10 và native có seq9/10. Ở phase 15, forced seq10 được phát tại 2,165 s, native seq10 đến cùng mốc Safety phát seq11, scheduler fixture xử lý Safety trước yield; native seq11 đến sau đó ngoài cửa sổ. Điều này giải thích mismatch ở snapshot được kiểm, không chứng minh mọi lần từ chối hay runtime. **3 PASS**, XML `_b23/m1/edge-current.xml` SHA256 `96cc15be6a7bfe9a9e8bdbb673925225276a458b2f3b936a33083f7ab5c48f13`; wrapper chỉ giữ một snapshot mỗi lịch và có thể ảnh hưởng chi phí CPU.

Từ base `a2f30142127c4a617d9fc3bc68f90368701d9449`, giả thuyết parity dựa trên ba snapshot trên đăng ký trước kỳ vọng callback không/có/không cho phase mới 35/45/55, cùng Safety 0, native một tick và Final tức thời. **3 PASS**, XML `_b23/m1/edge-parity-holdout.xml` SHA256 `bb7b9641a00088d3b9f4cf28463d9f9f8d547a958ed9a0aa2adc29dd98844f60`. Đây là dự báo seam callback trên ba lịch fixture ngoài mẫu, không dự báo BIND/B1 hay chứng minh mọi phase/scheduler.

### Tổng hợp hiện tại và đề xuất M2

M1 đã có 270 lịch policy fixture với gate C++ và bảng dự báo trước phiên: 240 `NO_BIND_NO_B1` với timeout dự báo có điều kiện theo bảng v2, 30 commit theo model selector. Các nhóm A–G đã có đối chứng một phần: thiếu application; ACK sau hủy; zero bị thay; writer chậm/đầy/lỗi; trễ một tick; identity/token/sequence; và sai UUID/receipt/application trong ledger. Các đối chứng dùng transport/physics/ACK hoặc cleanup giả; verifier campaign bốn ledger, mọi interleaving và feasibility DDS chưa được chứng minh. Test scan thiếu, noisy stamp lệch, iteration gap và contact là fixture, không phải acceptance. Model 270 được xây sau kết quả cũ; M1 vẫn `IMPLEMENTED_OFFLINE_ONLY`, chưa đủ căn cứ đóng.

**Finding cho M2:** với fixture queue đầy hoặc writer lỗi, `TrainingWorkerIO.stop` gọi `BackendControlSession.inhibit`, nhưng `BackendControlSession.transact` emit `CONTROL_REQUEST` trước `_port.submit`. Sink lỗi có thể làm emit ném trước submit: test quan sát không có request `OP_INHIBIT`, không có ACK, gate C++ tại cuối fixture `faulted=false`, queue chưa rỗng và không pending POLICY. Local ingress đã inhibit; `close_context`, RPC/transport và native plugin trong test là giả. Đây là phản ví dụ offline cụ thể, không khẳng định trạng thái native của một lượt Gazebo.

Tại base `d11f25f34f539d9b460b960535b85734b0100c9b`, hai biến thể tiếp tục gọi cả `TrainingWorkerIO.stop` và `close_context` production thay stub `close_context`; fake ROS context nhận `shutdown`. Cả queue đầy và writer lỗi vẫn không submit INHIBIT; gate C++ còn `faulted=false`, queue chưa rỗng, không pending POLICY. Native/policy regression **84 PASS**, XML `_b23/m1/queue-real-close-regression.xml` SHA256 `fa29c8d7faddd32c77cab4b75c9a9556694f5e355fb23b13350904e2ccb75caa`. Worker executor join, context/nodes, RPC và transport vẫn giả; test không chứng minh process hoặc native plugin đã cleanup.

### Seam bốn ledger của `_run_b2_soak` production

Từ base `86bf73419c443b7ecb3cf0aad0c04676a67599c9`, fixture tổng hợp 1.000 issuance/publication/application/B1 records có UUID và receipt key khớp, cùng sáu cửa sổ motion; fake IO trả 30 reset và 1.000 transition. Gọi nguyên `_run_b2_soak` production: baseline trả kết quả; đổi riêng một UUID ở B1 thành UUID khác vẫn duy nhất **hoặc** đổi riêng receipt key B1 sang key của record khác, hàm vẫn trả kết quả; bỏ một application thì hàm bác do count. Regression gồm bốn trường hợp này và bảy kiểm `_r08_motion_coverage`: **11 PASS**, XML `_b23/m1/soak-verifier-books-v2.xml` SHA256 `f5fdd73d6aaf73a64fd5980adbb40456c9e1ac2e86d8c8142217f9b77b1af7ee`.

Đây là phản ví dụ cho seam `_run_b2_soak` trên ledger/physics và transition tổng hợp: hàm đối chiếu số lượng/UUID duy nhất và motion coverage, không tự chứng minh UUID hoặc receipt key ở B1 khớp các sổ còn lại trong các mutation này. Kết quả có `collection_cutoff` từ fake IO, không phải R08 PASS. Chưa kiểm toàn bộ verifier/launcher độc lập hoặc khả năng tạo tình huống tương ứng ở runtime; không sửa production hoặc tiêu chí acceptance trong M1.

Đối chiếu tĩnh runner tại `46c3b7aa92e34e61d1fa89ee1d2e28546bb40e64`: sau `_run_b2_soak`, worker kiểm deadline, cleanup rồi ghi `worker-result`; parent kiểm worker exit, primary/cleanup, identity và deadline; controller kiểm unit/parent/guard/binding rồi hash file cho manifest. Không thấy bước join lại bốn ledger trong nhánh runner R08 đó; các lượt đọc bốn sổ tại nhánh R04b không áp dụng R08. Đây là phân tích source, không phải phép chạy launcher; chưa loại trừ verifier độc lập ngoài runner hoặc kết luận R08/acceptance.

Guard offline đối chiếu tập field và kiểu của B1 synthetic với B1 record thực do `policy_step` production fixture và C++ gate tạo, đồng thời giữ các mutation UUID/key và đối chứng mất application nói trên: **12 PASS**, XML `_b23/m1/soak-verifier-shape.xml` SHA256 `454ba3a90d6efd75d06229414d00c1a6497e279f8eb6dc1ec72f1b409fd9dde8`. Guard chứng minh shape và kiểu ở fixture, không chứng minh tính hợp lệ của mọi giá trị hay thay verifier độc lập.

### Checker join độc lập và giới hạn selection

Từ base `7ec056cd247f5d3d4266e9d1c1585cef59f838b4`, checker test-only join bốn sổ theo UUID/key, publisher/step, ownership, identity CDR, session/config/backend và `publish ≤ application ≤ cutoff`. Nó nhận baseline 1.000 record synthetic và một transition policy fixture có nhiều Final records; bác UUID B1 sai, key trỏ sang transition khác hoặc publication không có application, thiếu application, duplicate publication, sai session/step/cutoff/owner. Soak seam + checker **15 PASS**, XML `_b23/m1/four-ledger-selection-v5.xml` SHA256 `1190b647c651d5f864dbdc732f692702f89cfe1d4554429ecea2701780114885`.

Join này **chưa đủ kiểm selection**: đổi B1 sang receipt POLICY cũ cùng transition đã Applied trước cutoff vẫn qua checker join, trong khi `select_final_issued_at_cutoff` production chọn sequence lớn nhất. Với cùng bản sao bốn sổ được bỏ publication POLICY kế, hai stream receipt mô hình khác nhau ở SAFE_STOP `r_plus` làm selector production trả READY khi có và PENDING khi thiếu. Bốn sổ POLICY không đủ chứng minh `r_plus` SAFE_STOP; cần full `FINAL_PUBLISHED` CDR của publisher, thời điểm ingress nhận receipt và clock đánh giá, cùng binding/barrier để kiểm thứ tự, freshness và boundary. XML thử trước `_b23/m1/four-ledger-checker-v3.xml` SHA256 `8eee34f8af66ab352bb1cf628ff26967ebac2d254cf5c76df6cbe00262eecf32` giữ **1 FAIL** vì giả thuyết join sẽ bác mọi key khác là sai; không xóa hay đổi lịch sử. Checker hiện là đối chứng fixture, không phải verifier acceptance và không xác nhận toàn bộ quy tắc chọn/freshness.

Từ base `1c24cd6b8bd96bcf7efa429b3f20a789ccaee199`, một test-only reconstruction join full `FINAL_PUBLISHED` với `RECEIPT_RECEIVED` bằng key và nội dung CDR đã decode, dùng request BIND CDR làm action barrier, reset barrier từ lifecycle fixture và hai evaluation clock trong `OBSERVATION_81D_ASSEMBLED`. Selector core production chọn đúng B1 `55:18` và adjacent `55:19`; B1 key cũ bị comparator bác, thiếu Final hoặc CDR ingress khác bị bác, thiếu ingress r_plus cho PENDING, sai binding bị bác, steady age 500 ms READY và 500 ms +1 ns REJECTED. Hồi quy selection, join và soak seam **16 PASS**, XML `_b23/m1/full-stream-regression-v3.xml` SHA256 `e67b5c23eb581c6d018af3ffe7ef37b3ad640fe4f297b86ff03714db58207742`.

Đây là một fixture với clock, binding và transport mô hình; đối chiếu CDR theo nội dung decode, không tuyên bố raw bytes giống nhau. Reconstruction test-only chưa là verifier campaign, chưa chứng minh tính toàn vẹn dữ liệu thu thập hay selection của mọi lịch runtime.

Tại base `a0cbfd3e6fc4a990540a158e65a1b8f32a48758f`, hai mutation bổ sung giữ nguyên 1.000 record trong mỗi sổ nhưng đổi riêng final publish sequence bên trong receipt CDR hoặc application status CDR; checker test-only bác cả hai do CDR/key mismatch. Hồi quy join/full stream/soak seam **18 PASS**, XML `_b23/m1/four-ledger-cdr-final.xml` SHA256 `4c37548880b644193e158a647c256d6d205ef2d5d0f02235536cee29fd32f4d7`. Dữ liệu vẫn synthetic; đây không phải kết quả verifier campaign hay runtime.

Tại base `cc07c2096f8f76aaa72052b1b81b7a49c3684cc9`, tích hợp bảng v2 và checker trên **270 lịch**: 240 timeout giữ kiểm không BIND/B1 và cleanup fixture; mỗi lịch trong 30 commit join bốn sổ, dựng stream từ Final/ingress theo evaluation clock, gọi selector core, đối chiếu selected/adjacent với observation và B1, rồi bác B1 key khác. **270 PASS**, XML `_b23/m1/matrix-selection-full.xml` SHA256 `813661449ee23f7df43f1c17bca54e3d0139df4976decfe55c408f11e6ffedf1`; bảng v2 SHA `bba31a1cd72e23f861f60af633b55fb808447df487fac49e3a726a075a05519e` không đổi. Basetemp 251.392.000 B. Cả model dự báo lẫn các checker đều test-only, dựa trên dữ liệu và giả định fixture; chưa thay verifier campaign độc lập, chưa chứng minh ROS/DDS/native plugin/cleanup runtime hoặc đóng M1.

### Đối chứng E với full-stream selection

Từ base `5647f46d448bfbec5f8f3199956131b959e448b3`, bổ sung lịch giữ POLICY receipt đầu tiên thêm đúng 10 ms trước `ReceiptGate::Enqueue`: gate Applied, B1 commit và exact key/ledger được kiểm. Baseline, admission native trễ một tick, receipt native trễ một tick và cặp ACK giả một/hai tick đều được join bốn sổ và dựng full-stream selector; trong cặp ACK, physics fixture tiếp tục giữa request và ACK trễ. Lịch receipt callback Python trễ 10.000.001 ns trong khi native nhận ngay vẫn timeout freshness, không B1. Đây là các lịch fixture riêng, không phải cùng runtime trial. Hồi quy E/native/policy **90 PASS**, XML `_b23/m1/e-full-selection-regression.xml` SHA256 `93881f554f8b29b3a62f8372a6daf03d3d583f69d939facc36d73b2d394ceca2`; physics, RPC/ACK, transport và cleanup vẫn giả, không suy khả năng trễ DDS hoặc acceptance.

**PLAN_UPDATE_PROPOSAL — M2, chưa triển khai:** rà contract về evidence và cleanup trước khi chọn cách bảo đảm yêu cầu INHIBIT không bị mất chỉ vì sink lỗi. Một hướng cần đánh giá là đường cleanup dành riêng cho `OP_INHIBIT` vẫn gửi request được pin và kiểm ACK thật trong deadline, đồng thời giữ lỗi evidence đầu và báo cleanup không sạch khi không ghi được. Không giả ACK, không mở admission/POLICY, không thay semantics của các mutation khác hoặc ngưỡng Safety. Cần đối chứng production session + gate C++ cho queue đầy/writer lỗi trước submit và sau ACK, ACK muộn/sai identity/timeout, request lặp, cancel và lỗi kép; kiểm trình tự giữ zero/inhibit, owned futures, trạng thái gate, cleanup và first error. Việc chọn thiết kế phụ thuộc kiểm contract evidence, không xem đề xuất này là thay đổi đã được duyệt hoặc runtime authorization.

### Holdout zero-delay cho callback direct

Từ base `f874097947a4585dde4ebbd41d6a125683b90cf8`, trước khi chạy đặt kỳ vọng ba phase mới 5/15/25 ms với Safety offset 0 và Final/native delay 0 sẽ gọi callback `after_native_ingress` bằng direct witness chưa có receipt; không đặt kỳ vọng về commit. Ba lịch policy fixture với gate C++ đều thỏa callback, **3 PASS**. Phase 15 có B1 commit; 5 và 25 gặp `selected receipt lacks native application at/before cutoff`, không B1. Vì vậy callback direct là chưa đủ để dự đoán commit. XML `_b23/m1/direct-holdout-report.xml` SHA256 `3ac7ae2360092de9c6dce6658b2eb98ac56c1deab21cd8fa2d5c346987d9ea7d`, log SHA256 `701bb77ddb9b3b3223b330d22a49cf1db2876e33e202a655da2677ee9e582640`.

Các phase này ngoài 270 ban đầu và holdout 2/12/22 trước đó; mô hình clock, physics, RPC/ACK và cleanup vẫn giả. Dự báo chỉ về callback, chưa là oracle kết quả cho 30 lịch UNKNOWN hay DDS/runtime.

### Quan sát cutoff B1 trên ba phase holdout

Từ base `a5404e12e9dd59bc0e41d2eeeecc0417535a6359`, wrapper test-only ghi tối đa 32 bộ receipt/cutoff/application riêng biệt quanh `_prove_application` production. Phase 15 chứng minh POLICY receipt stamp 1,185 s có application 1,195 s trước cutoff 1,205 s. Với phase 5 và 25, một POLICY receipt stamp 1,205 s được chọn tại cutoff 1,205 s nhưng application của key đó là 1,215 s, nên production trả `B1SnapshotPending`; các lần sau trong mẫu cũng pending. Tổng số gọi là 3/1.897/1.921 tương ứng phase 15/5/25, 0 observation bị bỏ theo giới hạn. **3 PASS**, XML `_b23/m1/b1-cutoff-sample-v3.xml` SHA256 `2b960dcd006ade9aaeb621e6bda90570ec0cc962029145f9677b108b918d8006`.

Đây là assertion hậu kiểm các mốc đã quan sát trong fixture đơn luồng, không phải dự báo độc lập; wrapper đọc status và deserialize thêm, nên không đo chi phí runtime. Không suy lỗi runtime hay kết quả 30 lịch UNKNOWN. Các JSON sample nằm trong basetemp kèm XML; không sửa production.

### Thử dự báo kết quả trên phase holdout mới

Từ base `422d95db891f4665e3b41388434636247ad8e0d2`, giả thuyết rút ra từ phase 5/15/25 là parity của phase Safety/physics có thể phân biệt hai nhánh application ở Safety offset 0, Final/native delay 0. Trước khi chạy, đăng ký ba kỳ vọng mới: phase 35 commit, 45 timeout thiếu application trước cutoff, 55 commit. Với scheduler fixture và gate C++, **3/3 đúng**, XML `_b23/m1/outcome-holdout.xml` SHA256 `877fc8bfd74aa48ddb08b446beea1ad0b568f4b39220340f90fd627779b5227b`, log SHA256 `61e9565f021914ca67ac2cde0ddf49ee4d008df537c641e71c95182165dc2fa4`.

Đây là ba kết quả holdout dự báo trước, nhưng giả thuyết được tạo sau khi đọc các lịch khác; không chứng minh parity là điều kiện đủ cho mọi phase, Safety offset, scheduler hay 30 lịch UNKNOWN. Observation0, RPC/ACK, physics, transport và cleanup vẫn giả; không kết luận runtime hoặc đóng M1.

Một holdout khác từ base `6847d160ed68f9e0a8a41d392e91313dca42538e` đăng ký trước giả thuyết dịch phase nguyên 100 ms giữ commit cho Final/native delay 0. Hai phase 100/110 ms × ba Safety offset đều commit như dự báo: **6 PASS**; XML `_b23/m1/grid-outcome-holdout.xml` SHA256 `7b0a06f712f530dc0a6e874f8d92a4b54819a2987ad0cd86ef73ff6928e040a0`, log SHA256 `bf2f7d5f352e2f491f94a8ef5fbc76a969db014edaa2aae390b9fcb677796cac`. Helper lattice fixture được cho phép phase không âm ≥100 và dùng modulo; hồi quy holdout và model **10 PASS**, XML SHA256 `e81cf4ce7e95ef355a4ebe786a5be6ef5a50c705bf78ab5af6513caefce24323`. Đây vẫn là kiểm hữu hạn trên model đã biết kết quả lưới gốc, không chứng minh đầy đủ oracle 30 lịch hay tính tuần hoàn runtime.

### Pilot selector dự báo trước: có phản ví dụ

Từ base `65f9306131ef2e3119db95f3266ea9f9a8fd9ecb`, model pilot đăng ký trước receipt/application/cutoff cho phase 65/75/85, Safety 0 và delay 0; production `_prove_application`, ledger application và C++ gate được đối chiếu sau chạy. Phase 65 và 85 khớp dự báo pending. **Phase 75 phản bác model**: dự báo receipt/application/cutoff 1,185/1,195/1,205 s, thực tế 1,285/1,295/1,305 s và commit. Lệnh probe tường minh **2 PASS, 1 FAIL**; file tên `b23_m1_selector_oracle_probe.py` không tự thu vào suite mặc định và không xfail. XML `_b23/m1/selector-oracle-pilot.xml` SHA256 `1198ea2e70ae7117a69becd0e5bb19f5f466b59991b575a70f80c9c275466bcc`, log SHA256 `ec859b636599a10af80d4043b4a3c0a6db0ccf8cf9fe9f32fc66d17621243871`.

Model đã bỏ sót chọn target cutoff trước alignment: source tính target từ ROS clock tại lúc vào alignment, sau các bước chuẩn bị; fixture phase 75 thực chọn target 1,2 s thay vì 1,1 s như giả định. Chưa có model độc lập dự báo thời điểm vào seam này, callback scheduling và latest receipt/application cho 30 lịch; không thay expected của pilot theo dữ liệu vừa thấy. Runtime và M1 vẫn chưa được nghiệm thu.

Model v2 riêng từ base `6be98ba63b9f196fb090e913164412219cb32bdd` dùng giả thuyết preparation tiến 30 ms ROS rồi lấy biên scan trần và parity Safety, chỉ phase residue 5 ms, Safety 0 và delay 0. Trước khi chạy đăng ký ba phase mới 95/105/115: tương ứng receipt/application/cutoff lần lượt 1,285/1,295/1,305 s, 1,305/1,315/1,305 s, 1,285/1,295/1,305 s; dự báo commit/pending/commit. Cả ba khớp production `_prove_application`, application ledger và C++ gate, **3 PASS**. XML `_b23/m1/selector-oracle-v2.xml` SHA256 `0512530c63890960caff05f874732c45f336574a6d4035adb007a0383a2fd2d6`, log SHA256 `3353444ae54ff197bf293e810190ff87aa983b5d27b20bcc2842bcd6c787c062`.

Giả thuyết 30 ms và parity được xây sau phản ví dụ pilot; ba holdout mới chỉ kiểm subset đó và không chứng minh mọi interleaving hay 30 lịch residue 0. Pilot sai được giữ nguyên, không coi v2 là oracle đủ hoặc runtime evidence.

### Pilot selector residue 0 trên phase holdout

Từ base `45a19f1a9054dc762c9afc5c2f6078fa08bf58d3`, model riêng đăng ký trước receipt/application/cutoff cho phase 120/130 × ba Safety offset, Final/native delay 0. Với cutoff 1,4 s, model dự báo theo parity receipt tại 1,37 hoặc 1,38 s, application sau 10 ms và commit. Cả sáu lịch khớp `_prove_application`, exact key trong ledger application, `ReceiptGate::ConsumeNext` Applied và B1 commit: **6 PASS**, XML `_b23/m1/grid-selector-oracle.xml` SHA256 `9c2dae124f7d0abe450a901c83b05f10c4f105787d048735a525aa3a1f4f7f0a`, log SHA256 `ca315405df8fa16450c9cbf724b056656d9a754c99b3f06a598a9fdb710324a6`.

Model này suy từ scheduler fixture và các lượt trước, chỉ nhận hai phase holdout trên; chưa chứng minh công thức cho 30 lịch gốc, đặc biệt ranh giới phase/Safety làm target scan thay đổi. Clock, ACK, physics và cleanup là fixture; không coi đây là oracle độc lập đầy đủ hay runtime evidence.

Tại base `4ead2aa6c7a68ed849ffa195da8e93faedb2fe2e`, kiểm trước giả thuyết riêng ranh giới residue 70: với Safety ±10, target tăng một chu kỳ so với Safety 0. Sáu lịch mới phase 170/270 × ba Safety offset khớp receipt/application/cutoff dự báo và commit qua gate C++, **6 PASS**. XML `_b23/m1/grid-boundary-oracle.xml` SHA256 `4814b6461befe6f04a856ae36f946e5c393483e76f0c3f8e5de8661e3ebf8860`, log SHA256 `319099a366a77278331e79161390afe9bce4cd287118f31300e5a1fee9167e65`. Giả thuyết ranh giới được suy từ lịch phase 70 cũ và chỉ kiểm trên hai phase mới; chưa chứng minh đầy đủ 30 lịch hoặc scheduler runtime.

Tại base `9f3ea8133cf687b6f3725d761658af9656e45d44`, tổng hợp model target scan, ngoại lệ residue 70 và parity Safety để tính plan receipt/application/cutoff **trước** mỗi `policy_step` cho 30 lịch residue 0, delay 0. Cả 30 plan khớp B1 proof, application ledger, exact key Applied ở gate C++ và B1 commit: **30 PASS**, XML `_b23/m1/selector-model-30.xml` SHA256 `c8028954347f9cba53bb2e16c2c1088faffb402dbe3cc22690abb6cebfef23ce`, log SHA256 `d734635d8fbe26a44b0dc4c6878d32d21451fbe6c0706d1306abd9a0ab420082`. Đây là regression model trên chính 30 lịch đã được quan sát trước khi xây công thức; các holdout nói trên hỗ trợ kiểm ngoài mẫu nhưng không biến nó thành expectation độc lập lịch sử hay chứng minh liveness. 240 lịch còn lại chỉ có điều kiện cần NO_GEOMETRY, chưa có oracle kết quả; không kết luận acceptance/runtime hay đóng M1.

### Biên tuổi native tại closure BIND

Tại base `596d52f2df9d8a3989c76fbcc4fbdbabff7233b3`, fixture policy early bind tiến **steady clock chung** đến `native_receive_ns + age`, bảo đảm không quay lùi và không tiến ROS clock. Với 19.999.999 và 20.000.000 ns, closure production qua hai freshness check, gửi BIND và fixture hoàn thành qua gate C++; với 20.000.001 ns, closure trả `retry_alignment` trước BIND. Sau assertion ở ca stale, fixture chủ động phát lỗi để kết thúc, nên test không dự đoán kết quả retry về sau. Hồi quy closure/native gate/policy **88 PASS**, XML `_b23/m1/bind-age-regression.xml` SHA256 `e2d68cb52258f59f72eded3095ed42367244fd70cac2c14403a3dbbda9653783`. Lần thử ban đầu tiêm riêng `io.now` và lần dùng steady chung nhưng chưa xử lý retry thất bại được giữ trong `_b23/m1`, không dùng làm kết quả. Clock, RPC, transport và cleanup là fixture; không suy scheduler hay watchdog runtime.

Tại base `e795ad8810cacb9401c0ba3e19e5df4d52be254d`, đối chứng riêng giữ tuổi native đúng 20 ms ở check đầu và tiến steady clock chung thêm 1 ns khi fixture vào Safety lock; recheck production trả retry, không gửi BIND. Fixture chủ động kết thúc sau assertion, không suy outcome của retry. Hồi quy **89 PASS**, XML `_b23/m1/bind-lock-regression.xml` SHA256 `4259e0a7eab629772abaaea03b0f554e0767329cdd8b52e399fbb1b9193a9812`. Lock wrapper và thời gian chờ là mô hình, không đo contention runtime.

### Đối chiếu A–G theo fixture hiện tại

Đường test policy chính là `ros2_ws/src/mecanum_nav_rl/test/test_b23_m1_policy_chain.py::test_m1_real_policy_step_one_virtual_schedule`; `b23_m1_native_gate_probe.py::test_native_gate_policy_chain` gọi cùng fixture với gate C++ qua bridge. Các hàng dưới là kết quả của từng biến thể, không mặc định lỗi của biến thể này xảy ra ở biến thể khác. Cleanup fixture thường hold/inhibit ingress, abort B1 nếu đang mở và gọi control inhibit giả; gate nhận `Invalidate`. Ngoại lệ queue lỗi được ghi riêng dưới đây.

| Nhóm | Scenario hoặc test | Kết quả/lỗi đầu được assertion | Cleanup và giới hạn |
|---|---|---|---|
| A | `native_gate_missing_application` | Gate đã Applied nhưng status bị bỏ; `TimeoutError: POLICY step missing facts before deadline`, không B1 | Inhibit giả qua gate; không chứng minh mất status transport thật |
| B | `native_gate_cancel_late_ack` | Hủy, ACK future giả hoàn tất sau inhibit; không rearm/POLICY/B1 | Gate invalidate; future, RPC và native plugin giả |
| C | `native_gate_zero_superseded` | Closure trả retry trước BIND khi Safety tick thay output; sau retry fixture timeout `POLICY step missing facts before deadline` | Inhibit giả; timeout sau retry không được quy trực tiếp cho tick |
| D | `native_gate_queue_writer_{0,5,25,100}ms`, `native_gate_queue_writer_{full,error}_real_close` | Delay kiểm producer tiếp tục; full: `capacity exceeded`; error: `queued worker evidence writer failed` với nguyên nhân `OSError` | `stop`/`close_context` production nhưng context/RPC giả; emit lỗi trước submit nên không có INHIBIT ACK, gate còn queue và không thể coi cleanup native đạt |
| E | `b23_m1_e_full_selection_probe.py::test_delay_case_full_selection` và `test_ack_delay_pair_full_selection` | Native admission/receipt một tick và ACK một/hai tick qua ledger + selector; callback Python receipt trễ 10.000.001 ns timeout, không B1 | Scheduler, physics, ACK và cleanup fixture; không bao phủ mọi ordering |
| F | `native_gate_bad_token`, các `native_gate_wrong_*`, `native_gate_duplicate`, `native_gate_conflict`, `native_gate_lost_receipt` | Sai token: `policy_admission_wait_expired`; sai identity/source: fault binding tương ứng; conflict `publication_key_content_conflict`; mất receipt: `final_publication_sequence_gap`; duplicate nguyên nội dung được phân loại Duplicate | Fault gate, sau đó fixture inhibit; transport CDR/DDS thật chưa kiểm |
| G | `b23_m1_four_ledger_checker_probe.py`, `b23_m1_full_stream_selection_probe.py`, `b23_m1_soak_verifier_probe.py` | Checker test-only bác UUID/key/CDR mismatch và thiếu application; full stream gọi selector production kiểm selected/adjacent; seam `_run_b2_soak` vẫn trả kết quả với B1 UUID/key sai trong dữ liệu synthetic | Các checker không phải verifier campaign; mutation sau thu thập, không phải lỗi phát sinh tại runtime |

Oracle **cho chính scheduler fixture** được tính trước phiên bằng `b23_m1_fixed_plan_probe.py`: 240 timeout/no BIND và 30 commit có selector plan. Model được dựng sau khi xem các lịch cũ, đã có holdout riêng và một pilot bị phản bác được giữ nguyên; đây là regression có điều kiện của fixture, không phải expectation độc lập lịch sử cho bộ 270. Fixture có transport/physics/ACK/cleanup mô hình và không chứng minh runtime; phần thiếu để audit M1 cần được đánh giá theo yêu cầu Owner, không tự chuyển trạng thái acceptance.

Bổ sung đối chứng cận trong sau lock: tuổi trước lock 19.999.999 ns, tiến steady 1 ns trong lock, vẫn qua BIND; cận 20.000.000 ns trước lock tiến 1 ns thì retry như trên. Focused **5 PASS**, XML `_b23/m1/bind-lock-inclusive.xml` SHA256 `fa3f84f9680db911054f8e468ac26ba33c56ac2bdc2b989f07cf57d2fd5ef350`; lock và clock vẫn là fixture.

Kiểm tổng trên source tại base `a72d1b771bf1fcfa84642747b92f7ed0034a295f` cùng bổ sung cận trong nêu trên: 270 lịch theo bảng v2, gate/policy, biên BIND, bốn ledger, full-stream selector, seam soak và E **383 PASS**, 209,43 s; XML `_b23/m1/total-focused-final.xml` SHA256 `bc44d40f9712e47445534d7dc0770c7cbe226918fc7c3678a7e7d45b7b8c912f`, log SHA256 `3e66fde9a99b5653024bbc62eddc8db4f4b67855bb8c129fcd83fcb1269db693`, bảng plan SHA256 `bba31a1cd72e23f861f60af633b55fb808447df487fac49e3a726a075a05519e`. Diff commit từ `626ce61` tới base chỉ gồm report và file trong `test/`, `git diff --check` sạch; không thay production. Đây là bằng chứng offline trên fixture, không phải runtime/acceptance.

Tại base `8b8ee1e0f27320e8a2ace6bbe5af8397de5cd770`, để biến thể 20.000.001 ns **tiếp tục sau retry** thay vì chủ động dừng: callback đầu trả retry và chưa BIND; một BIND xuất hiện sau đó, fixture cuối cùng báo `TimeoutError: POLICY step missing facts before deadline: joined lifecycle freshness age expired`, không có B1 commit. Cleanup fixture gửi INHIBIT và gate ghi `Invalidate` trạng thái `(faulted, empty, pending) = (1, 1, 0)`; RPC và clock vẫn giả. Không kết luận retry đầu gây timeout sau. Hồi quy gate/policy/biên **91 PASS**, XML `_b23/m1/bind-retry-regression.xml` SHA256 `acd9b141ae6b227a10f847953fdf39faadf157d52b2ae3a00a345bec4c2f36c7`.
