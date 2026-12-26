"""Kiểm toán độc lập về phương pháp. Không nhập mô hình hay mã sản phẩm."""
import ast,hashlib,os,json,graphlib,time,sys
from pathlib import Path as P
j,w,f,r,n,t,e,d,s=[P(os.environ[k]) for k in 'J W F R N T E D S'.split()]
def digest(p):
 with p.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
print('Kiểm toán một lần. PID',os.getpid(),'monotonic',time.monotonic())
freeze=j/'FREEZE.sha256'
assert digest(freeze)=='21a8f025b5bf4f337d507110ef94b3ea966ce7ee67e8b8e0b80adb0551c1a500'
for item in freeze.read_text().splitlines():
 h,b=item.split('  ')
 assert (j/b).resolve()==j/b and digest(j/b)==h
pins=json.loads((j/'pins.json').read_text())
issues=[]
def test(name,ok):
 print('KHỚP' if ok else 'THIẾU',name)
 if not ok:issues.append(name)
test('toàn bộ tệp tham chiếu trực tiếp trong pins',all(digest(P(k))==v for k,v in pins['files'].items()))
packet=(j/'DECISION.md').read_text()
def body(p,start,stop,words):
 section='\n'.join(p.read_text().splitlines()[start-1:stop])
 offsets=[section.find(x) for x in words]
 test(f'{p.name} {start}–{stop} '+str(words), min(offsets)>=0 and offsets==sorted(offsets))
def functions(p):
 return {m.name:m for m in ast.walk(ast.parse(p.read_text())) if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef))}
def calls(fn,name):
 return sorted(a.lineno for a in ast.walk(fn) if isinstance(a,ast.Call) and isinstance(a.func,ast.Attribute) and a.func.attr==name)
rr=functions(r);ee=functions(e/'executors.py');ff=functions(t)
test('phát tách đôi, không có await giữa hai publish bảo đảm transaction',calls(ff['_on_accepted'],'publish')==[279,300])
body(r,18917,18951,['poll(final=True)','inhibit_confirmed','supervisor.cleanup','verify_final'])
body(r,19220,19240,['worker.process.returncode','worker_window.poll','_stop_parent'])
body(r,19309,19318,['worker_inhibit_confirmed','final_close_confirmed'])
body(n,2458,2472,['/cmd_vel','captured_twist_'])
body(n,3921,3940,['steady_clock_now_','PublishCallbackFault','push_back'])
body(n,1039,1097,['selected_receipt_', 'WriteAxis(ecm, false','WriteAxis(ecm, true','pending_applied_receipt_'])
body(n,1244,1266,['Publish(bits)','Acquire()', 'SetAngularVelocity','SetLinearVelocity'])
body(n,4930,4955,['fetch_or','fetch_and(grant)','compare_exchange_strong','fetch_and(~grant)'])
body(n,4451,4459,['WatchdogExpired','Invalidate'])
body(n,4654,4678,['local_zero_override_','pending_applied_receipt_','applied_final_publish_sequence'])
body(n.parent/'receipt_gate.cpp',351,361,['anchored_','kWatchdogNs','HasFreshQueuedSafeStop'])
body(s,3004,3017,['SIGINT','SIGTERM','SIGKILL'])
body(r,11011,11050,['stop_requested = True','backend_status_executor_stop.set()'])
body(r,11068,11097,['backend_status_executor.shutdown','backend_status_executor_thread.join'])
body(r,11186,11201,['allow_join=False','if not self.backend_status_executor_stop.is_set()'])
body(r,6578,6615,['reset_scope.current()', 'allow_wait=allow_wait if token is not None else None'])
body(r,6221,6227,['2_000_000','64','0.010'])
body(r,6641,6654,['allow_join','< 10_000_000','yield_batch()'])
body(e/'executors.py',654,669,['_pending_tasks','popleft'])
body(e/'executors.py',780,825,['wait_set.wait','_executor_triggered','wt.is_ready','sub.handle.pointer','_make_handler(sub'])
body(e/'event_handler.py',96,108,['_ready_to_take_data = True','_ready_to_take_data = False'])
body(e/'callback_groups.py',98,118,['can_execute','beginning_execution','ending_execution'])
body(e/'executors.py',573,613,['_executor_event = True','beginning_execution','take_from_wait_list(entity)','gc.trigger()', 'await call_coroutine()', 'Task(', '_pending_tasks[task]'])
test('take natif via handle à 470'.replace('natif via handle à','qua handle tại'),calls(ee['_take_subscription'],'take_message')==[470])
body(r,7650,7796,['bytes(raw)','deserialize_message(wire'])
body(w/d/'runtime_simulation/local_training_ingress.py',1007,1204,['_on_backend(', '_join_physics(', '_retain_physics_pair('])
body(r,17940,17958,['reset_episode','policy_step','terminated','reset_episode'])
body(r,16426,16433,['policy_adapter_issued','policy_final_published','policy_backend_applied','b1_transition_committed'])
camp=json.load(open('artifacts/simulation/roadmap_b_b23/campaign.json'))
test('29 ca, capacity 1',len(camp['cases'])==29 and camp['guard_capacity']==1)
test('không kéo dài hạn',camp['deadlines_ns']['watchdog']==100000000 and camp['run_budgets_s']['smoke_fault_task']==dict(active=120,cleanup=60))
ad=json.load(open(f/'AD-03.v1.json'));b=json.load(open(w/'AD-02.v1.json'))
test('liên kết quyết định',ad['AD-02.sha256']==digest(w/'AD-02.v1.json') and 'HELD' in ad['AD-01 trích nguyên văn'] and 'unselected' in b['nguyên_văn'] and 'severe failure' in ad['trích nguyên văn'])
test('phạm vi và phủ định',all(a in packet for a in ['AD-01','AD-02','AD-03','UNKNOWN','NO-GO','0/29','RUNTIME_NOT_APPROVED','173,048176','giữ nguyên','không take'.capitalize()]))
# Tìm thứ tự topo của các ràng buộc nhân quả. Chu trình phủ định lịch.
def topo(name,chains,possible):
 g=graphlib.TopologicalSorter()
 for chain in chains:
  a=chain.split()
  for u,v in zip(a,a[1:]):g.add(v,u)
 try:result=' → '.join(g.static_order())
 except graphlib.CycleError:result=''
 test(name,bool(result)==possible)
 print(result or 'chu trình, loại được theo tiền đề')
topo('P0-1 Final đọc xong, chủ treo khi có khóa, Parent không thể thu hồi',[
 'đọc khóa_treo publish nhả thu_hồi','khóa_treo chết phát_hiện publish'],True)
topo('P0-1 receipt đã đến, HELD trước khi backend biết',[
 'phát receipt nhận NEW HELD','NEW chết phát_hiện đóng_Final HELD fault_native'],True)
topo('P0-1 setter đã cấp trước lỗi có thể trả sau',[
 'CAS_L fault trả_L zero','CAS_L trả_L'],True)
topo('Đối chứng AD-01 không cấp CAS sau fault trong cùng segment',[
 'CAS_hợp_lệ fault','fault CAS_hợp_lệ'],False)
topo('P0-2 chặn ở wrapper không cứu pending',[
 'wait STOP pending yield H_bị_từ_chối','pending yield'],True)
topo('P0-2 nếu chỉ giữ chỗ trước handler',[
 'giữ_chỗ mutation STOP kiểm_lại từ_chối','giữ_chỗ kiểm_lại'],True)
topo('P0-2 khi H thực sự là entry thì không có mutation sớm',[
 'entry_H mutation','mutation STOP entry_H'],False)
topo('P0-2 một đường thất bại không cần treo',[
 'H take hủy_guard trigger_lỗi','take trigger_lỗi callback_không_tới'],True)
topo('P0-2 biên expiry và reset khi reader còn đầu',[
 'G wait hết_hạn reopen kiểm_đầu','G hết_hạn kiểm_đầu'],True)
topo('P0-2 mất trạng thái khi chết giữa take và retain',[
 'H take chết mất_RAM','take chết Parent_thấy'],True)
print('Phát hiện A1 nghiêm trọng. Không có cạnh bắt buộc từ phát hiện của Parent đến biên publish hoặc CAS. Không thể chứng minh đóng khi mất chủ. AD-01 chỉ cục bộ.')
print('Phát hiện A2 nghiêm trọng. Thiết kế đặt tiền đề entry_H trùng kiểm nguồn và giữ độc quyền head. Chưa có chứng minh trên Jazzy cho event, pending, service, nhánh trigger lỗi và việc callback thực sự đã vào. Hợp đồng không cho coi giữ chỗ là handler.')
print('Phát hiện A3. Khi wait 10 ms về lúc 3 ms, deadline 2 ms có thể chặn H dù W1 cũ còn gọi handler đầu. Chưa chứng minh giữ lịch, tuổi và fairness. Không nâng hạn.')
print('AD-02 không giải quyết selected hay lỗi trigger sau take. AD-03 không miễn mất dữ liệu thường, không chứng minh containment. Không xác nhận rollback của hiệu lực đã phát.')
print('Giới hạn. Cùng tác nhân, tiến trình Python khác, AST, văn bản ghim và quan hệ nhân quả độc lập với model.py. Các lịch là giả thiết đối kháng, không phải trace DDS hoặc bằng chứng hiện thực primitive. Không thực thi ROS, không đọc lại kết quả model để làm oracle.')
print('Số kiểm tra đối chiếu chưa khớp',len(issues),issues)
print('NO-GO / INCOMPLETE. Mã 2 biểu thị còn chặn thiết kế, mã 3 có thêm mục đối chiếu thiếu.')
sys.exit(3 if issues else 2)
