import ctypes as c,sys,time,threading
from pathlib import Path
tag=sys.argv[1]
lib=c.CDLL(str(Path(tag,'mock.so').resolve()))
sys.path.insert(0,str(Path('checks').resolve()))
from common import *
uncaught=[]
threading.excepthook=lambda e:uncaught.append(e.exc_value)
sys.unraisablehook=lambda e:uncaught.append(e.exc_value)
ptr=c.c_void_p
rx=c.CFUNCTYPE(None,c.c_char,c.c_int64,ptr,c.c_size_t,c.c_char_p)
def signature(name,out,*args):
 fn=getattr(lib,name);fn.restype=out;fn.argtypes=list(args)
 return fn
g=signature('mock_g',ptr)()
r=signature('mock_r',ptr)()
signature('attach',c.c_bool,ptr,ptr,rx,c.POINTER(ptr))
signature('inspect_graph',c.c_bool,ptr,c.c_int64)
signature('detach',c.c_bool,c.POINTER(ptr))
signature('fire',None,c.c_int,c.c_char_p,c.c_size_t)
signature('arrived',c.c_bool,c.c_int)
signature('resume_mock',None,c.c_int)
signature('reset_mock',None,c.c_int)
def fire(k):
 a=(FIX/('0.'+k)).read_bytes() if k!='C' else b''
 lib.fire(ord(k),a,len(a))
def release(k):lib.resume_mock(ord(k))
def race(order,reverse):
 lib.reset_mock(0)
 ticks=time.monotonic_ns
 window=Window(SID,E,DIGEST,io.BytesIO(),pin_factory=lambda *a:m.measurement(*a,'SYNTHETIC'))
 cap=m.Capture(Observer(proof(),SID,91,PART),Clock(E,ticks()),Stability(1,2),window,ticks)
 cap.worker.start()
 cap.event('O',ticks(),E,GRAPH)
 cap.event('C',ticks(),E,0,K)
 cap.event('C',ticks(),E,SEC,K)
 for i in range(21):cap.event('P',ticks(),E,((1,2),i,i*10*MS,ZERO))
 log=[];done={k:threading.Event() for k in order}
 @rx
 def receive(side,t,p,n,meta):
  k=side.decode()
  raw=c.string_at(p,n)
  if k=='O':raw=[tuple(s.split('\t')) for s in raw.decode().splitlines()]
  with cap.lock:
   log.append(('lock',k,t,ticks()))
   cap.event(k,t,E,raw,meta.decode())
  done[k].set()
 h=ptr()
 assert lib.attach(g,r,receive,c.byref(h))
 assert h
 def run(k):
  if k=='O':assert lib.inspect_graph(h,ticks()+SEC)
  else:fire(k)
 threads=[]
 for k in order:
  log.append(('start',k,ticks()))
  th=threading.Thread(target=run,args=(k,))
  threads.append(th);th.start()
  assert lib.arrived(ord(k))
  log.append(('sampled',k,ticks()))
 for k in order[::-1] if reverse else order:
  log.append(('release',k,ticks()))
  release(k)
  if before or not reverse:assert done[k].wait(1)
  else:time.sleep(.001)
 for th in threads:th.join(2);assert not th.is_alive()
 assert lib.detach(c.byref(h))
 cap.finish(ticks()+SEC)
 print('R1',order,reverse,log,cap.errors,window.errors)
 locks=[x for x in log if x[0]=='lock']
 assert all(e.is_set() for e in done.values())
 assert ''.join(x[1] for x in sorted(locks,key=lambda x:x[2]))==order
 assert ''.join(x[1] for x in locks)==(order[::-1] if before and reverse else order)
 if before and reverse:assert cap.errors[0]=='rollback/mono'
 else:
  assert not cap.errors and not window.errors and window.anchor==SEC
  assert [s['envelope']['received_mono_ns'] for s in cap.scans]==[x[2] for x in locks if x[1]!='O']
 cap=m.Capture(Observer(proof(),SID,91,PART),Clock(E,locks[-1][2]),Stability(1,2),window,ticks)
 cap.event('O',locks[-1][2]-1,E,GRAPH)
 assert cap.errors[-1]=='rollback/mono'
 print('đối chứng rollback',cap.errors[-1])
ticks=time.monotonic_ns
class Host:
 gz_node=g
 ros_node=r
 def __init__(self,n):
  self.n=n
  self.q=self.clean=0
  self.block=threading.Event()
  self.left=threading.Event()
 def bind_owner(self,configure,state):
  self.state=state
  return self.n!=10
 def initialize_unpaused(self):
  if self.n==11:raise ValueError('init')
  return self.n!=12
 def quiescent(self):
  self.q+=1
  if self.n==13:return False
  if self.n==14:raise RuntimeError('quiescent')
  return True
 def cleanup(self,end):
  self.clean+=1
  if self.n==15:self.block.wait(2)
  self.left.set()
  return True
def setup(n):
 lib.reset_mock(n)
 host=Host(n)
 a=m.Native(host)
 cap=m.Capture(Observer(proof(),SID,91,PART),Clock(E,ticks()),Stability(1,2),None,ticks)
 try:
  a._connect(cap,E,lib)
  assert n in (0,7,8,13,14,15,19,20)
 except (ValueError,RuntimeError) as ex:
  expected={10:'owner',11:'init',12:'startup'}.get(n,'attach')
  assert str(ex)==expected,(n,ex)
  print(n,expected)
 return a,cap,host
def partial():
 for n in range(20):
  a,cap,host=setup(n)
  expected=n not in (7,8,9,13,14,19)
  for _ in range(2):
   if n==14:reject('quiescent',a.detach,ticks()+SEC)
   else:assert a.detach(ticks()+SEC)==expected
  assert host.q==1
  v=lib.stats()
  print('thu hồi',n,expected,v,'slot',bool(a.handle))
  assert v==(0 if n in (1,2,10,18) else 101 if n in (7,8,9,19) else 1)
  if n not in (1,2,10,18):
   release('G');fire('G')
   if n not in (3,5,9,16,17):release('R');fire('R')
   if n not in (3,4,5,6,9,16,17):fire('C')
   host.state(1,2,1,1,ZERO)
   assert cap.total==0 and not cap.errors and not cap.log
  if n==15:
   t=ticks()
   reject('cleanup/timeout',a.cleanup,t+30*MS)
   assert 25*MS<=ticks()-t<500*MS
   host.block.set()
   assert host.left.wait(1)
   assert a in a.retained
   assert not a.cleanup(ticks()+SEC) and host.clean==1
  else:
   for _ in range(2):assert a.cleanup(ticks()+SEC)==expected
   assert (a in a.retained)!=expected and host.clean==int(expected)
def active(k,timeout):
 a,cap,host=setup(0)
 th=threading.Thread(target=fire,args=(k,))
 th.start()
 assert lib.arrived(ord(k))
 a._start_close()
 for _ in range(100):
  if lib.unsub_count()==1:break
  time.sleep(.001)
 assert a.closer.is_alive() and a.handle and a in a.retained
 other='R' if k=='G' else 'G'
 release(other);fire(other)
 assert not cap.total
 t=ticks()
 if timeout:
  reject('detach/timeout',a.detach,t+30*MS)
  assert 25*MS<=ticks()-t<500*MS
  assert not a.cleanup(ticks()+SEC) and a in a.retained
 release(k)
 th.join(1)
 a.closer.join(1)
 assert not th.is_alive() and not a.closer.is_alive() and cap.total==1 and not cap.errors
 assert not a.handle
 if timeout:
  reject('detach/timeout',a.detach,ticks()+SEC)
  assert a in a.retained
 else:
  assert a.detach(ticks()+SEC) and a.cleanup(ticks()+SEC)
 print('đang chạy',k,'timeout',timeout,'ns',ticks()-t,cap.total)
def mixed():
 a,cap,host=setup(0)
 th=threading.Thread(target=fire,args=('G',))
 th.start()
 assert lib.arrived(ord('G'))
 p=threading.Thread(target=host.state,args=(1,2,1,10*MS,ZERO))
 p.start()
 def poll():
  with a.ordered() as t,cap.lock:cap.clock.check(t,E)
 t=threading.Thread(target=poll)
 t.start()
 time.sleep(.004)
 assert p.is_alive() and t.is_alive()
 release('G')
 for obj in th,p,t:obj.join(1);assert not obj.is_alive()
 assert cap.scans[0]['rx']<cap.log[0][1]<=cap.clock.last and not cap.errors
 assert a.detach(ticks()+SEC) and a.cleanup(ticks()+SEC)
 print('G/P/poll',cap.scans[0]['rx'],cap.log[0][1],cap.clock.last)
def blocked_unsubscribe():
 a,cap,host=setup(20)
 a._start_close()
 assert lib.arrived(ord('U'))
 release('G');fire('G')
 t=ticks()
 reject('detach/timeout',a.detach,t+30*MS)
 assert 25*MS<=ticks()-t<500*MS and not cap.total and a in a.retained
 release('U')
 a.closer.join(1)
 assert not a.closer.is_alive() and not a.cleanup(ticks()+SEC)
 print('PASS Unsubscribe quá hạn')
def combined():
 class Synthetic(m.Native):
  kind='SYNTHETIC'
  def bind(self,cap,epoch):
   self.cap=cap
   self._connect(cap,epoch,lib)
 for n in (3,4,9,11,12):
  lib.reset_mock(n)
  a=Synthetic(Host(n))
  f=Channel('ok')
  res=session(a,'joint'+str(n),SessionLink(f,ticks()))
  assert not res['ok'] and res['first']=={11:'init',12:'startup'}.get(n,'attach')
  assert f.mail==[(0,'failure',res['first'])]
  assert res['receipt']['detached']==res['receipt']['clean']==(n!=9)
  assert not a.cap.worker.is_alive() and a.cap.w.sink.closed
  assert (a in a.retained)==(n==9)
  assert lib.stats()==(101 if n==9 else 1)
 print('PASS Manager/SessionLink/attach')
if __name__=='__main__':
 assert not m.RUNTIME
 for order in ('GRO','ROG','OGR'):
  for rev in (False,True):race(order,rev)
 mixed()
 partial()
 for k in 'GR':
  for timeout in False,True:active(k,timeout)
 blocked_unsubscribe()
 combined()
 assert not uncaught,uncaught
 print('PASS F3 R1')
