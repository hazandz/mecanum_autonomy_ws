"""Phiên đo cô lập, không dùng lifecycle sản xuất."""
from contextlib import contextmanager,nullcontext
from copy import copy
import sys,os,ctypes as c,threading,queue,time,hashlib,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import assets,storage
from contracts import dump,sha,parse,A
from wire import require,decode,LIMIT
from guards import Clock,Stability,Observer,MS,SEC,integer
from engine import Window,envelope,record,reconstruct
from watchdog import Deadline,SessionLink
RUNTIME=False

class Output:
 def __init__(self,root,session=None):
  self.root=root
  if session is None:
   require(root.parent==storage.directory(storage.ZONE/'reg') and root.resolve()==root,'path')
  else:
   require(root==storage.session(session)/'writer' and root.parent==Path.cwd(),'path')
  storage.create(root)
  storage.sync(root.parent)
  self.pin=storage.pin(root)
  self.raw=storage.fresh(root/'raw.ndjson')
 def seal(self,w,events,receipt):
  report=w.finish()
  counts=receipt.get('accounting',{})
  receipt['drain']=not w.queue and report['persisted']==report['callbacks'] and counts.get('complete',False)
  receipt['window']=report['window_consistent']
  files={'raw.ndjson':w.raw_hash.hexdigest()}
  with self.raw as f:
   f.flush()
   f.verify()
   receipt['flush']=True
   os.fsync(f.fileno())
  for name,data in [('events.json',dump(events)),('trace.json',w.trace()),
     ('comparison.ndjson',b''.join(dump(dict(v,n=k))+b'\n' for k,v in w.results.items()))]:
   require(storage.pin(self.root)==self.pin,'writer/replaced')
   with storage.fresh(self.root/name) as f:
    record(f,data)
    os.fsync(f.fileno())
    f.verify()
   files[name]=sha(data)
  fd=storage.folder(self.root)
  try:os.fsync(fd)
  finally:os.close(fd)
  receipt['fsync']=True
  for name,h in files.items():
   require(sha(storage.load(self.root/name))==h==sha(assets.ct.read(self.root,name)),'hash')
  receipt.update(readback=True,files=files)
  return report

def rmw_info(fields):
 require(len(fields)==4,'rmw/metadata')
 result={}
 for i,(key,raw) in enumerate(zip(('publication','reception','source_ns','received_ns'),fields)):
  value=int(raw)
  require(0<=value<(1<<(64 if i<2 else 63)),'rmw/range')
  result[key]=value
  result[key+'_available']=value!=((1<<64)-1 if i<2 else 0)
 return result

def physics(values):
 import math
 w,x,y,z=values[12:]
 require(all(map(math.isfinite,values)) and abs(math.hypot(w,x,y,z)-1)<1e-9,'quaternion')
 # Chuyển vận tốc world sang hệ body bằng ma trận quay chuyển vị.
 def rotate(a,b,c):
  return [(1-2*(y*y+z*z))*a+2*(x*y+w*z)*b+2*(x*z-w*y)*c,
          2*(x*y-w*z)*a+(1-2*(x*x+z*z))*b+2*(y*z+w*x)*c,
          2*(x*z+w*y)*a+2*(y*z-w*x)*b+(1-2*(x*x+y*y))*c]
 return dict(quaternion_wxyz=values[12:],twist_body=rotate(*values[6:9])+rotate(*values[9:12]),
             nominal_delta=[v-u for v,u in zip(values,(0,0,.10,0,0,0))],paused=False)

class Capture:
 def __init__(self,obs,clock,state,window,now):
  self.obs,self.clock,self.state,self.w,self.now=obs,clock,state,window,now
  self.errors=[]
  self.session_errors=None
  self.log=[]
  self.scans=[]
  self.total=self.dropped=self.prior=0
  self.jobs=queue.Queue(64)
  self.lock=threading.RLock()
  self.opened=False
  self.last_stamp=None
  self.closed=False
  self.begin=None
  self.last_rx=None
  self.telemetry=[]
  self.sequences={}
  self.worker=threading.Thread(target=self.writer,daemon=True)
 def fail(self,err):
  with self.lock:
   value=str(err) or type(err).__name__
   self.errors.append(value)
   if self.session_errors is not None:self.session_errors.append(value)
 def writer(self):
  while True:
   job=self.jobs.get()
   try:
    if job is None:return
    meta,raw,row=job
    self.w.receive(meta,raw,drain=False)
    self.w.drain(now=self.now())
    row['written']=self.w.journal[-1]['persisted']
    if self.w.errors:self.fail(self.w.errors[0])
   except Exception as e:self.fail(e)
   finally:self.jobs.task_done()
 def event(self,k,t,epoch,body,source=''):
  with self.lock:
   scan=k in ('G','R')
   row=None
   try:
    if scan:
     self.total+=1
     if len(self.scans)>=256:
      self.dropped+=1
      raise ValueError('callback/overflow')
     row=dict(index=self.total-1,source=source,side=k,rx=t,epoch=epoch,status='rejected')
     self.scans.append(row)
     raw=bytes(body)
     row.update(size=len(raw),sha256=sha(raw))
     require(len(raw)<=LIMIT,'size')
     row['raw']=raw.hex()
    if k in ('R','C') and hasattr(self,'binding'):require('\t' in source,'rmw/missing')
    if k in ('R','C') and '\t' in source:
     source,*fields=source.split('\t')
     info=rmw_info(fields)
     if scan:row['rmw']=info
     else:self.telemetry.append([t,k,info])
     for name in ('publication','reception'):
      key=(k,name)
      v=info[name] if info[name+'_available'] else None
      if key in self.sequences:
       old=self.sequences[key]
       require(old is v is None or old is not None and v==old+1,'rmw/sequence')
      self.sequences[key]=v
    require(not self.closed,'late')
    now=self.now()
    require(integer(t)<=integer(now),'future/mono')
    self.clock.check(t,epoch)
    if not scan:self.log.append((k,t,epoch,body,source))
    if k=='O':
     self.obs.graph(t,body)
     return
    if k=='C':
     self.obs.source(k,source)
     self.clock.update(t,epoch,body)
     return
    if k=='P':
     ids,it,stamp,values=body
     if len(values)==16:self.telemetry.append([t,k,physics(values)])
     elif hasattr(self,'binding'):raise ValueError('quaternion')
     self.state.add(ids,it,stamp,values[:12])
     if self.opened:self.obs.fresh(t)
     return
    self.obs.source(k,source)
    if not self.opened and not self.state.stable:
     self.prior+=1
     row['status']='before_stability'
     return
    self.obs.fresh(t)
    sim,witness=self.clock.witness(t,epoch)
    require(self.state.stable and sim>=self.state.base[-1],'unstable')
    require(0<=now-witness<200*MS,'witness')
    if not self.opened:
     require(self.obs.last<t,'observer/before')
     self.opened=True
     self.begin=sim
    self.last_rx=t
    stamp=decode(k,raw)['stamp']
    require(self.state.base[-1]<=stamp<=sim and sim-stamp<=500*MS,'freshness')
    self.last_stamp=stamp
    meta=envelope(self.w.pin,k,'anchor' if self.total-self.prior<=2 else 'sample',sim,witness,t,now)
    row['envelope']=meta
    try:self.jobs.put_nowait((meta,raw,row))
    except queue.Full:raise ValueError('writer/overflow')
    row['status']='admitted'
   except Exception as e:self.fail(e)
 def abandon(self,deadline):
  # Phiên đã lỗi. Không seal khi còn khả năng callback đang xử lý.
  # Chỉ đóng tệp sau khi luồng ghi rời hàng chờ.
  def stop():
   with self.lock:self.closed=True
   self.jobs.put(None)
   self.worker.join()
   self.w.sink.close()
  pending=threading.Thread(target=stop,daemon=True)
  pending.start()
  pending.join(max(0,(deadline-self.now())/SEC))
  require(not pending.is_alive() and self.w.sink.closed,'writer/timeout')
 def finish(self,deadline):
  with self.lock:self.closed=True
  self.jobs.put(None,timeout=max(0,(deadline-self.now())/SEC))
  self.worker.join(max(0,(deadline-self.now())/SEC))
  require(not self.worker.is_alive() and not self.jobs.unfinished_tasks,'writer/timeout')
  require(self.now()<deadline,'drain/timeout')
 def accounting(self,detached,early=0):
  admitted=sum(x['status']=='admitted' for x in self.scans)
  persisted=sum(bool(x.get('persisted')) for x in self.w.journal)
  queued=self.jobs.qsize()
  unfinished=self.jobs.unfinished_tasks
  joined=not self.worker.is_alive()
  pending=len(self.w.queue)
  rejected=self.total-self.prior-admitted
  return dict(callbacks=self.total,early=early,prior=self.prior,admitted=admitted,
   journal=len(self.w.journal),persisted=persisted,rejected=rejected,dropped=self.dropped,
   queue=queued,unfinished=unfinished,window_queue=pending,joined=joined,
   active_callbacks=0 if detached else None,unrecorded=admitted-len(self.w.journal),
   complete=bool(joined and detached and not (pending or queued or unfinished or rejected or self.dropped or early)
                 and persisted==admitted==len(self.w.journal)))
 def evidence(self):
  evidence=dict(log=self.log,scans=self.scans,total=self.total,prior=self.prior,dropped=self.dropped,errors=list(self.errors))
  if hasattr(self,'binding'):evidence.update(binding=self.binding,telemetry=self.telemetry,base=self.state.base)
  return evidence

def measurement(sid,epoch,digest,kind):
 require(str(uuid.UUID(sid))==sid and uuid.UUID(sid).version==4 and kind in ('SYNTHETIC','LIVE'),'session')
 require(digest==assets.verify(),'manifest')
 return dict(session=sid,measurement_epoch=integer(epoch),manifest=digest,kind=kind,
     schema='dp15.measurement/1',scene=A,profile='B2_GENERIC_2D_V1')

def configure_server(config,emit):
 # Được gọi bên tiến trình chủ world. Hàm emit chuyển dữ liệu một chiều.
 require(RUNTIME,'RUNTIME_NOT_APPROVED')
 plugin=c.CDLL(str(assets.C/'native/libprobe.so'))
 post,forward=callback(emit)
 plugin.configure_owner.argtypes=[c.c_void_p,c.c_char_p,post]
 plugin.configure_owner.restype=c.c_bool
 require(plugin.configure_owner(config,os.fsencode(assets.D/assets.W),forward),'config')
 return plugin,forward

class Native:
 """Bộ nối ctypes. Không tạo node, tiến trình hoặc context khi chưa cấp quyền."""
 kind='LIVE'
 now=staticmethod(time.monotonic_ns)
 # Nếu chưa chứng minh dừng, giữ cả callback ctypes, host và thư viện.
 retained=set()
 def __init__(self,host):
  self.handle=c.c_void_p()
  self.lifecycle=threading.Lock()
  self.closer=None
  self.stopped=False
  self.gate=None
  self.stop_at=0
  self.held=c.c_uint64()
  self.close_error=None
  self.timed_out=False
  self.cleanup_started=False
  self.cleaned=False
  self.host=host
 def bind(self,cap,epoch):
  require(RUNTIME,'RUNTIME_NOT_APPROVED')
  if getattr(self,'relay',None) is not None:
   self.host.activate(self,cap,epoch)
   return
  self._connect(cap,epoch,c.CDLL(str(assets.C/'native/libingress.so')))
 def _connect(self,cap,epoch,lib):
  self.lib=lib

  ptr=c.c_void_p
  rx=c.CFUNCTYPE(None,c.c_char,c.c_int64,ptr,c.c_size_t,c.c_char_p)

  @rx
  def receive(side,t,p,n,meta):
   try:
    k=side.decode()
    raw=c.string_at(p,n)
    if k=='C':
     sec,ns=map(int,raw.split(b'\t'))
     require(sec>=0 and 0<=ns<SEC,'stamp')
     raw=sec*SEC+ns
    elif k=='O':raw=[tuple(line.split('\t')) for line in raw.decode().splitlines()]
    cap.event(k,t,epoch,raw,meta.decode())
   except Exception as e:cap.fail(e)
  def state(world,link,it,stamp,data):
   try:
    require(bool(data),'postupdate')
    with self.ordered() as t:
     if t is not None:cap.event('P',t,epoch,((world,link),it,stamp,tuple(data[:16])))
   except Exception as e:cap.fail(e)
  self.keep=(receive,state)
  slot=c.POINTER(ptr)
  for fn,ret,args in (
    (self.lib.attach,c.c_bool,[ptr,ptr,rx,slot]),
    (self.lib.detach,c.c_bool,[slot]),
    (self.lib.inspect_graph,c.c_bool,[ptr,c.c_int64]),
    (self.lib.reserve_turn,ptr,[ptr,c.c_int64]),
    (self.lib.wait_turn,c.c_int64,[ptr]),
    (self.lib.end_turn,None,[ptr])):
   fn.argtypes=args
   fn.restype=ret
  self.retained.add(self)
  try:
   require(self.host.bind_owner(configure_server,state) is True,'owner')
   require(self.lib.attach(self.host.gz_node,self.host.ros_node,receive,c.byref(self.handle))
           and self.handle,'attach')
   require(self.host.initialize_unpaused() is True,'startup')
  except Exception:
   self._start_close()
   raise
 @contextmanager
 def ordered(self,end=0):
  with self.lifecycle:
   closed=self.closer is not None
   if not closed:
    turn=self.lib.reserve_turn(self.handle,end)
    require(turn,'ingress/closed')
  if closed:
   yield None
   return
  try:
   t=self.lib.wait_turn(turn)
   require(t>=0,'timeout' if end and self.now()>=end else 'ingress/closed')
   yield t
  finally:self.lib.end_turn(turn)
 def poll(self,end):
  require(self.now()<end,'timeout')
  ok=self.lib.inspect_graph(self.handle,end)
  require(self.now()<end,'timeout')
  require(ok,'graph')
  self.host.wait_until(min(end,self.now()+20*MS))
 def _release(self):
  try:
   if getattr(self.host,'phases',None) is not None:self.host.phases.sample('before/collector')
   if self.handle and hasattr(self.lib,'gate_counts'):
    values=(c.c_uint64*2)()
    require(self.lib.gate_counts(self.handle,values),'gate')
    self.gate=dict(issued=values[0],released=values[1],held=values[0]-values[1])
   if self.handle and self.stop_at and hasattr(self.lib,'detach_until'):
    ok=self.lib.detach_until(c.byref(self.handle),c.c_int64(self.stop_at),c.byref(self.held))
   else:ok=not self.handle or self.lib.detach(c.byref(self.handle))
   quiet=self.host.quiescent() is True
   self.stopped=ok and quiet
  except Exception as e:self.close_error=e
 def _start_close(self):
  with self.lifecycle:
   if self.closer is None:
    self.closer=threading.Thread(target=self._release,daemon=True)
    self.closer.start()
 def detach(self,end):
  self.stop_at=end
  self._start_close()
  self.closer.join(max(0,(end-self.now())/SEC))
  if self.closer.is_alive() or self.now()>=end:self.timed_out=True
  require(not self.timed_out,'detach/timeout')
  if self.close_error:raise self.close_error
  return self.stopped
 def cleanup(self,end):
  if not self.stopped or self.timed_out:return False
  with self.lifecycle:
   if self.cleanup_started:return self.cleaned
   self.cleanup_started=True
  result=[]
  def finish():
   try:result.append(self.host.cleanup(end) is True)
   except Exception as e:result.append(e)
  worker=threading.Thread(target=finish,daemon=True)
  worker.start()
  worker.join(max(0,(end-self.now())/SEC))
  require(not worker.is_alive() and self.now()<end,'cleanup/timeout')
  if result and isinstance(result[0],Exception):raise result[0]
  if result==[True]:
   self.cleaned=True
   self.retained.discard(self)
   return True
  return False

class Manager:
 def run(self,io,wd,sid,epoch,root):
  receipt=dict(session=sid,epoch=epoch)
  cap=out=None
  report={}
  errors=wd.failures
  phases=[]
  budget=Deadline(wd.limit.start)
  bound=False
  def signal_failure():
   if errors and isinstance(wd,SessionLink):wd.failure()
  active=0
  def phase(n,name):
   nonlocal active
   t=io.now()
   if name in ('drain','flush','cleanup'):
    # Không nhảy qua hạn pha cũ. Khi lỗi vẫn phải giới hạn thời gian dọn.
    budget.ends[n]=min(budget.ends[n],t+(5,5,15)[n-2]*SEC)
    wd.limit.ends[n]=budget.ends[n]
    if not errors and (t<budget.last or t>=budget.ends[active]):errors.append('timeout')
    budget.enter(n,t)
    active=n
   budget.check(n,t)
   if name=='stable':
    budget.enter(1,t)
    active=1
   phases.append((name,t))
   if errors:
    signal_failure()
    return
   if isinstance(wd,SessionLink) and name in ('stable','drain','flush','cleanup'):
    wd.notify(1 if name=='stable' else n)
  try:
   phase(0,'preflight')
   require(io.kind=='SYNTHETIC' or (type(io) is Native and RUNTIME),'RUNTIME_NOT_APPROVED')
   digest=assets.verify()
   if isinstance(io,Native) and getattr(wd.port,'integrated',False):
    io.host.prepare(io,epoch,sid,digest,budget.ends[0])
   proof,domain,partition=wd.port.attest(sid,epoch,digest)
   require(proof['epoch']==epoch and proof['manifest']==digest and wd.scan(),'attestation')
   pins=proof['processes']
   require(set(pins)==set(proof['owners'].values()) and len(set(pins.values()))==3
           and all(wd.known.get(pid)==(birth,fd) for pid,birth,fd in pins.values()),'binding')
   receipt.update(manifest=digest,kind=io.kind)
   obs=Observer(proof,sid,domain,partition)
   phase(0,'init')
   integrated=getattr(wd.port,'integrated',False)
   require(io.kind=='SYNTHETIC' or integrated,'session/output')
   out=Output(root,sid if integrated else None)
   w=Window(sid,epoch,digest,out.raw,ticks=io.now,
            pin_factory=lambda *args:measurement(*args,io.kind))
   cap=Capture(obs,Clock(epoch,io.now()),Stability(*obs.ids),w,io.now)
   cap.session_errors=errors
   cap.worker.start()
   bound=True
   io.bind(cap,epoch)
   phase(0,'observe')
   stage=0
   while True:
    budget.check(stage,io.now())
    io.poll(budget.ends[stage])
    rows=wd.scan()
    require(all(pid in rows for pid,_,_ in pins.values()),'lost owner')
    if isinstance(wd,SessionLink):
     current=wd.port.attest(sid,epoch,digest)
     require(current==(proof,domain,partition),'identity change')
    with (io.ordered(budget.ends[stage]) if isinstance(io,Native) else nullcontext(None)) as sampled, cap.lock:
     now=io.now()
     budget.check(stage,now)
     if cap.errors:raise ValueError(cap.errors[0])
     if sampled is None:moving=cap.clock.check(now,epoch)
     else:
      cap.clock.check(sampled,epoch)
      moving=copy(cap.clock).check(now,epoch)
     if cap.obs.last is not None:cap.obs.fresh(now)
     if cap.opened:require(moving,'stall/window')
     if not stage and cap.state.stable and moving and cap.obs.last is not None and (not integrated or cap.w.anchor is not None):
      phase(0,'stable')
      stage=1
     if cap.w.anchor is not None and not any(p[0]=='anchor' for p in phases):
      require(now<budget.ends[0] and stage==1,'anchor/timeout')
      phase(1,'anchor')
     if len(cap.w.results)>=10 and not any(p[0]=='warmup' for p in phases):phase(1,'warmup')
     if cap.total-cap.prior>=222:
      require(cap.total-cap.prior==222 and not cap.dropped,'excess')
      if (cap.obs.last>cap.last_rx and cap.state.last[1]>=cap.clock.value and
          not cap.jobs.unfinished_tasks and len(cap.w.results)==110):
       phase(1,'capture')
       receipt['observed']=True
       break
  except Exception as e:
   if not errors or errors[-1]!=str(e):errors.append(str(e) or type(e).__name__)
  finally:
   signal_failure()
   def attempt(fn):
    try:return fn()
    except Exception as e:
     errors.append(str(e) or type(e).__name__)
     signal_failure()
   if bound:
    attempt(lambda:phase(2,'drain'))
    receipt['detached']=attempt(lambda:io.detach(budget.ends[2]) if isinstance(io,Native) else io.detach()) is True
    if not receipt['detached']:errors.append('detach')
    signal_failure()
    abandoned=isinstance(io,Native) and not receipt['detached']
    attempt(lambda:(cap.abandon if abandoned else cap.finish)(budget.ends[2]))
    receipt['accounting']=cap.accounting(receipt['detached'],len(getattr(getattr(io,'relay',None),'early',[])))
    if isinstance(io,Native) and io.held.value:
     receipt['accounting']['active_callbacks']=io.held.value
    receipt['gate_before_detach']=getattr(io,'gate',None)
    if not receipt['accounting']['complete']:errors.append('accounting')
    attempt(lambda:phase(3,'flush'))
    if not abandoned and not cap.worker.is_alive():
     report=attempt(lambda:out.seal(cap.w,cap.evidence(),receipt)) or {}
    if not abandoned and not cap.worker.is_alive() and not out.raw.closed:attempt(out.raw.close)
    receipt['callbacks']=cap.total
    receipt['before_stability']=cap.prior
    attempt(lambda:budget.check(3,io.now()))
    attempt(lambda:phase(4,'cleanup'))
    receipt['clean']=attempt(lambda:io.cleanup(budget.ends[4])) is True
    if not receipt['clean']:errors.append('cleanup')
    attempt(lambda:budget.check(4,io.now()))
    if (cap.dropped or cap.total-cap.prior!=222) and 'accounting' not in errors:errors.append('accounting')
   else:
    if out:attempt(out.raw.close)
    if isinstance(io,Native) and getattr(io,'relay',None) is not None:
     attempt(lambda:io.detach(budget.ends[2]))
     attempt(lambda:io.cleanup(budget.ends[4]))
   signal_failure()
   ok=wd.finish(receipt) if bound or isinstance(wd,SessionLink) else False
  return dict(ok=ok,phases=phases,receipt=receipt,report=report,errors=list(wd.failures),
              first=next(iter(wd.failures),None),watchdog=wd.history)

def live_entry(host,port,start,sid,epoch,root):
 require(RUNTIME,'RUNTIME_NOT_APPROVED')
 return Manager().run(Native(host),SessionLink(port,start),sid,epoch,root)

def callback(emit):
 post=c.CFUNCTYPE(None,c.c_uint64,c.c_uint64,c.c_uint64,c.c_int64,c.POINTER(c.c_double))
 @post
 def forward(world,link,it,stamp,data):
  emit(world,link,it,stamp,tuple(data[:16]) if data else None)
 return post,forward
