"""Thử liên kết tại biên cấm. Không gọi constructor Live hay tạo Node."""
import os,sys,signal,threading,time,uuid,ctypes as c,fcntl,io,errno
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path('checks').resolve()),str(Path('src').resolve())]
import manager as m,storage as st,packet as p,supervisor as sv
from processes import Trial
from channel import Channel,pair,now
from handoff import Handoff
from boundary import Live
from contracts import dump,parse,sha
from passive import interval
from guards import SEC,MS
from watchdog import Deadline

assert not m.RUNTIME and not sv.LIVE_SIGNALS and p.LIVE_AUTHORITY is None
out=st.ZONE/sys.argv[1]
out.mkdir()
def empty():
 assert now()+400*SEC<int(os.environ['DEADLINE_NS'])
 assert not Path('/proc/self/task',str(os.getpid()),'children').read_text().strip()
def reject(why,f,*a):
 try:f(*a)
 except (ValueError,OSError) as e:assert why in str(e),(why,str(e))
 else:raise AssertionError(why)

def handoff():
 a,b=pair()
 tx,rx=[Channel(q,'post',os.getpid()) for q in (a,b)]
 owner=NS(entities=None,error=None,error_lock=threading.Lock())
 h=Handoff()
 _,cb=m.callback(Live.forwarder(owner,h))
 data=(c.c_double*16)(*([0.]*12+[1.,0.,0.,0.]))
 def call(i):cb(1,2,i,i*10*MS,data)
 call(0);call(1)
 entered=threading.Event()
 doing=threading.Event()
 def drain(x):
  if x[2]==0:
   entered.set()
   assert doing.wait(1)
  tx.send('P',x)
 def concurrent():
  assert entered.wait(1)
  doing.set()
  call(2)
 thread=threading.Thread(target=concurrent)
 thread.start()
 h.bind(drain)
 thread.join(1)
 assert not thread.is_alive()
 call(3)
 result=[rx.recv(now()+SEC) for _ in range(4)]
 assert [item[1][2] for item in result]==list(range(4)) and not h.pending and not owner.error
 assert h.stop()==[4,[1,2,3,30000000]]
 call(4)
 assert str(owner.error)=='post/stopped' and tx.tx==4
 a.close();b.close()
 st.save(out/'post.json',dump(result))
 h=Handoff()
 h([1,2,0,0,[0.]])
 reject('iteration',h,[1,2,2,20000000,[0.]])
 h=Handoff()
 h([1,2,0,0,[0.]])
 reject('send',h.bind,lambda x:(_ for _ in ()).throw(OSError('send')))
 reject('send',h.stop)
 print('PASS PostUpdate ctypes, bind đồng thời, IPC, stop, iteration, lỗi gửi',flush=True)
handoff()
interval(0,199999999)
for t in (200000000,200000001):reject('continuous',interval,0,t)
print('PASS A01 199999999 200000000 200000001')
for i in range(5):
 d=Deadline(now())
 if i:d.enter(i,d.start+1)
 d.check(i,d.ends[i]-1)
 reject('timeout',d.check,i,d.ends[i])
print('PASS 5 hạn pha')
def sending():
 port=sv.Port(True,[])
 port.subreaper()
 a,b=os.pipe()
 pid=os.fork()
 if not pid:
  os.close(b)
  os.read(a,1)
  os._exit(0)
 os.close(a)
 try:
  port.census()
  pin=port.seen[pid]
  for error,code in [(ProcessLookupError(errno.ESRCH,'mock'),'NOT_FOUND'),(PermissionError(errno.EPERM,'mock'),'DENIED'),(OSError(errno.EIO,'mock'),'FAILED'),(TimeoutError(errno.ETIMEDOUT,'mock'),'UNKNOWN')]:
   with patch('signal.pidfd_send_signal',side_effect=error):
    reject('mock',port.send,pid,pin,signal.SIGINT,now()+SEC)
   assert port.trace[-1][2]['result']==code
  with patch('supervisor.same_image',return_value=False),patch('signal.pidfd_send_signal') as call:
   reject('executable',port.send,pid,pin,signal.SIGINT,now()+SEC)
   assert not call.called
 finally:os.close(b)
 for _ in range(100):
  port.exit_reap(port.census())
  if port.exits:break
  time.sleep(.003)
 assert port.exits=={pid:0} and not port.census()
 port.owner.close()
 st.save(out/'send.json',dump(port.trace))
 print('PASS 4 lỗi gửi, thay identity, EOF, reap')
sending()
empty()
class Short(io.BytesIO):
 def write(self,b):return len(b)-1
reject('short write',m.record,Short(),b'1234')
with st.fresh(out/'quota') as f:
 f.left=2
 reject('quota',f.write,b'123')
assert st.load(out/'quota')==b''
d=out/'moved'
st.create(d)
with st.fresh(d/'p') as f:
 d.rename(out/'old')
 st.create(out/'replacement')
 reject('replaced',f.write,b'x')
assert (out/'old/p').read_bytes()==b''
print('PASS quota, short write, đổi đích sau mở')
for mode in ('queue','join'):
 event=threading.Event()
 cap=m.Capture(None,None,None,NS(journal=[],queue=[],receive=lambda *a,**kw:event.wait(.5)),now)
 cap.worker.start()
 cap.jobs.put((None,b'',{}))
 if mode=='queue':cap.jobs.put((None,b'',{}))
 try:
  reject('writer/timeout',cap.finish,now()+30*MS)
  result=cap.accounting(True)
  assert not result['complete'] and not result['joined'] and result['unfinished']
  if mode=='queue':assert result['queue']>=2
  st.save(out/(mode+'.json'),dump(result))
 finally:
  event.set()
  cap.worker.join(1)
 assert not cap.worker.is_alive()
 print('PASS',mode,result)
for case in ('type','outside'):
 r=sv.supervise(Trial(case),8*SEC)
 st.save(out/(case+'.json'),dump(r))
 assert not r['ACK'] and not r['residue'] and any(x.startswith(('endpoint','observer/')) for x in r['errors']),r['errors']
 print('PASS',case,r['errors'])
 empty()
for fault in ('no_supervisor','bad_supervisor','save_failure','preflight_hang','busy','config','quota'):
 key=str(uuid.uuid4())
 pkt=p.schema(key,p.binding())
 if fault=='config':pkt['binding']['mapping']['compare.py']='0'*64
 path=st.ZONE/'packets'/(key+'.json')
 digest=st.save(path,dump(pkt))
 st.save(path.with_suffix('.sha256'),digest.encode())
 if fault=='busy':
  lock=os.open(st.ZONE/'locks/exclusive',os.O_RDWR)
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 if fault=='quota':
  original=os.statvfs
  os.statvfs=lambda _:NS(f_bavail=0,f_frsize=4096)
 try:res=p.run(key,digest,77,str(st.ZONE/'sessions'),fault='' if fault in ('busy','config','quota') else fault)
 finally:
  if fault=='busy':os.close(lock)
  if fault=='quota':os.statvfs=original
 empty()
 st.save(out/(fault+'.json'),dump(res))
 assert not res.get('accepted')
 state=st.ZONE/'state'/key
 if fault in ('busy','config','quota','preflight_hang'):
  assert not state.exists()
  if fault=='preflight_hang':assert res['error']=='TIMEOUT'
  else:assert {'busy':'busy','config':'binding','quota':'quota'}[fault] in res['detail']
 else:
  home=st.session(parse(st.load(state))['session'])
  assert not (home/'readback.json').exists()
  if fault=='save_failure':assert res['detail']=='EVIDENCE_INCOMPLETE'
  else:
   note=parse(st.load(home/'incomplete.json'))
   assert res['error']==note['status']=='EVIDENCE_INCOMPLETE'
   assert note['evidence']['manager']==sha(st.load(home/'writer/manager.json'))
   assert note['evidence']['issues'] and note['evidence']['writer'] is None
   assert note['evidence']['unverified_first']=='writer/io'
 print('PASS',fault,res.get('detail'),flush=True)
