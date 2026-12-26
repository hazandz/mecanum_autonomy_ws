from check import *
from collections import Counter
def get(p,*items):
 lines=(L/p).read_text().splitlines()
 return [json.loads(lines[i-1]) for i in items]
n,w=get('native-events.jsonl',193,195)
d,a,j,r=get('worker-events.jsonl',966,1082,1083,1113)
assert len({(x['run_id'],x['invocation_id']) for x in (n,w,d,a,j,r)})==1
assert [n['kind'],w['kind'],d['event'],a['event'],j['event'],r['event']]==['B23_RECEIPT_GATE_RESULT','B23_WATCHDOG_INVALIDATED','W1_PAUSE_APPLICATION_WAIT_STARTED','B23_EXACT_INGRESS_CALLBACK','NATIVE_APPLICATION_JOINED','RESET_W1']
n,w=n['fields'],w['fields']
d,a,j,r=[x['facts'] for x in [d,a,j,r]]
assert int(n['key'])==int(w['watermark'])==d['final_publish_sequence']==a['final_publish_sequence']==j['publish_sequence']==r['publish_sequence']==34
assert j['iteration']==a['physics_iteration']==97 and a['status_sequence']==1140
start=int(n['accepted_receive_steady_ns'])
assert start==d['gate_accepted_steady_ns']==int(w['last_accepted_ns'])
t=a['dds_receive_steady_ns']
assert t==j['status_received_ns']
deadline=d['deadline_ns']
assert deadline==start+100000000
print('Rebound ns gate, A97, hạn, invalidation, join, RESET_W1',start,t,deadline,w['steady_ns'],j['steady_ns'],r['steady_ns'])
print('từ A97 đến hạn, join, RESET_W1 và phần quá hạn',deadline-t,j['steady_ns']-t,r['steady_ns']-t,r['steady_ns']-deadline)
assert (deadline-t,j['steady_ns']-t,r['steady_ns']-t,r['steady_ns']-deadline)==(90599112,152856029,173048176,82449064)
campaign=load(P('artifacts/simulation/roadmap_b_b23/campaign.json'))
assert len(campaign['cases'])==29 and 'R08' in campaign['cases']
print('campaign 29',campaign['deadlines_ns'],campaign['cases']['R08'])
for k,v in rows(R/'candidate.sha256').items():
 ck(R/k,v);print(k,v)
for x in [R/'ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/local_training_ingress.py',P('ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/safety_supervisor_node.py')]:
 p=x.relative_to(R) if x.is_absolute() else x
 assert x.read_bytes()==git('show','HEAD:'+str(p))
 print(p,h(x))
seq=lambda p: [P(k).resolve() for k in p.read_text().split()[1:] if k!='\\']
dep=Counter(seq(O/'test_backend_invariants.cpp.o.d'))
print('trùng đường dẫn sau resolve',[(str(k),v) for k,v in dep.items() if v>1])
old=T.read_text();new=(O/T).read_text()
tests=lambda s:re.findall(r'^TEST(?:_F|_P)?\([^\n]+',s,re.M)
assert [l for l in tests(new) if not l.startswith('TEST(T05COracle,')]==tests(old)
print('đăng ký TEST trực tiếp cũ, mới',len(tests(old)),len(tests(new)))
print('các dòng gỡ khỏi diff',[l for l in (O/'oracle.diff').read_text().splitlines() if l.startswith('- ')])
assert not any(re.search(r'SKIP|DISABLED|XFAIL|EXPECT_NEAR|ASSERT_NEAR',l,re.I) for l in (O/'oracle.diff').read_text().splitlines() if l.startswith('+'))
for x in [O/'logs/focus.xml',O/'logs/backend.xml',O/'logs/receipt.xml']:
 print(x.name,h(x))
print('thời điểm',time.monotonic())
