"""Tiến trình chuyên trách, không gọi middleware, chờ đồng bộ hay ghi đĩa khi còn con."""
import ctypes,os,signal,time,uuid,select,secrets,fcntl
from pathlib import Path
import manager as m,storage,receipts
from host import identity
from channel import pair,Channel,report,now
from guards import SEC,MS
from watchdog import Ownership,Deadline
from wire import require

ROLES=('server','bridge','collector')
LIVE_SIGNALS=False
LEVELS=(signal.SIGINT,signal.SIGTERM,signal.SIGKILL)
def same_image(pid):
 import sys
 return os.path.samefile('/proc/'+str(pid)+'/exe',sys.executable) and Path('/proc',str(pid),'cmdline').read_bytes()==Path('/proc/self/cmdline').read_bytes()
def reason(e):return str(e) or type(e).__name__

class Port:
 def __init__(self,synthetic,trace):
  self.root=os.getpid()
  self.owner=Ownership(self.root,os.getuid())
  self.trace=trace
  self.synthetic=synthetic
  self.exits={}
  self.seen={}
  self.last=None
  self.roles={}
  self.images=set()
  self.sid=None
 def subreaper(self):
  require(len(list(Path('/proc/self/task').iterdir()))==1 and
          ctypes.CDLL(None).prctl(36,1,0,0,0)==0 and not self.census(),'subreaper')
 def census(self):
  # Một thread có thể biến mất giữa iterdir và children. Bỏ toàn bộ
  # ảnh dở, tối đa hai lần lấy mới, không phát tín hiệu trên ảnh dở.
  for attempt in range(3):
   try:
    rows=self.owner.census()
    break
   except (ProcessLookupError,FileNotFoundError):
    if attempt==2:raise
  for pid,(parent,uid,start,fd,target) in rows.items():
   require(pid not in self.exits and self.seen.setdefault(pid,(start,fd))==(start,fd),'reuse')
   require(identity(pid)[:2]==(parent,start),'ancestry')
   # Khi exit đã bắt đầu, exe có thể biến mất trước khi pidfd sẵn sàng.
   # Không dùng lần đọc thất bại làm quyền gửi hoặc bằng chứng exit.
   if pid not in self.images and not select.select([fd],[],[],0)[0]:
    try:match=same_image(pid)
    except (ProcessLookupError,FileNotFoundError):match=False
    if match:
     self.images.add(pid)
     self.trace.append([now(),'image',pid,start])
  if self.last!=rows:
   self.trace.append([now(),'census',rows])
   self.last=rows
  return rows
 def send(self,pid,pin,sig,end):
  row=dict(pid=pid,pin=list(pin),role=self.roles.get(pid,'descendant' if pid in self.seen else 'unknown'),
           session=self.sid,uid=os.getuid(),signal=int(sig),before=now(),result='IDENTITY_MISMATCH',errno=None)
  try:
   require((self.synthetic and not m.RUNTIME or m.RUNTIME and LIVE_SIGNALS) and sig in LEVELS,'BLOCKED/authority')
   rows=self.census()
   if pid in self.exits:row['result']='ALREADY_EXITED'
   require(pid in rows and self.seen[pid]==pin and rows[pid][2:4]==pin,'BLOCKED/identity')
   birth,fd=pin
   par,start,state=identity(pid)
   row.update(parent=par,birth=start,fd=fd)
   require((par,start)==(rows[pid][0],birth),'BLOCKED/identity')
   if state=='Z' or select.select([fd],[],[],0)[0]:
    row['result']='ALREADY_EXITED'
    raise ValueError('BLOCKED/gone')
   if now()>=end:
    row['result']='UNKNOWN'
    raise ValueError('BLOCKED/deadline')
   require(same_image(pid),'BLOCKED/executable')
   require(identity(pid)[:2]==(par,birth) and self.census()[pid][2:]==(birth,fd,pid)
           and not select.select([fd],[],[],0)[0] and now()<end,'BLOCKED/recheck')
   signal.pidfd_send_signal(fd,sig)
   row['result']='DISPATCHED'
   self.trace.append([now(),'DISPATCHED',pid,birth,fd,int(sig)])
  except OSError as e:
   row.update(errno=e.errno,result='NOT_FOUND' if isinstance(e,(ProcessLookupError,FileNotFoundError))
              else 'DENIED' if isinstance(e,PermissionError) else 'UNKNOWN' if isinstance(e,TimeoutError) else 'FAILED')
   raise
  finally:
   row['after']=now()
   self.trace.append([row['after'],'attempt',row])
 def exit_reap(self,rows):
  for pid,(par,uid,birth,fd,_) in rows.items():
   if par!=self.root:continue
   info=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG|os.WNOWAIT)
   if info is None:continue
   require(info.si_pid==pid and info.si_uid==uid,'exit/identity')
   code=info.si_status if info.si_code==os.CLD_EXITED else -info.si_status
   self.trace.append([now(),'exit',pid,code])
   final=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG)
   require(final==info,'reap')
   self.exits[pid]=code
   self.trace.append([now(),'reap',pid,True])

def classify(code,role,manager):
 if code not in (81,82):return {-15:'LAUNCHER_MANAGED_ESCALATION',-9:'FORCED_TERMINATION'}.get(code)
 unknown='EXIT_CAUSE_UNVERIFIED'
 if role!='collector' or not manager:return unknown
 a=manager['receipt'].get('accounting',{})
 errors=manager['errors']
 if code==81 and 'detach/timeout' in errors and type(a.get('active_callbacks')) is int and a['active_callbacks']>0:
  return 'CALLBACK_ACTIVE_AT_DEADLINE'
 if code==82 and ('writer/timeout' in errors or 'drain/timeout' in errors) and (
    a.get('joined') is False or type(a.get('unfinished')) is int and a['unfinished']>0):
  return 'WRITER_DRAIN_TIMEOUT'
 return unknown

def supervise(job,cap=None,context=None):
 # Một supervisor mới cho mỗi phiên, kể cả kiểm thử.
 synthetic=job.kind=='SYNTHETIC'
 require(synthetic or m.RUNTIME,'RUNTIME_NOT_APPROVED')
 require(cap is None or synthetic,'limits')
 start=context['start'] if context else now()
 budget=Deadline(start)
 hard=min(budget.ends[4],start+cap) if cap else budget.ends[4]
 reserve=min(6*SEC,(hard-start)//3)
 # Giữ phần cuối của trần thử cho xác minh và ghi bền sau thu hồi.
 tail=550*MS if context and cap else 0
 sid=context['session'] if context else str(uuid.uuid4())
 domain=context['domain'] if context else secrets.randbelow(100)+1
 partition='dp15_'+sid.replace('-','')
 require((synthetic and not m.RUNTIME) or (m.RUNTIME and context and context.get('mode')=='LIVE'
         and job.kind=='LIVE' and getattr(job,'authorized',False)),'RUNTIME_NOT_APPROVED')
 if context:
  job.home,job.pin=storage.session(sid),context['pin']
  storage.enter(job.home,job.pin)
 else:job.home,job.pin=storage.reserve(sid)
 root=job.home/'writer'
 locks=storage.folder(storage.ZONE/'locks')
 try:lock=os.open('domain-'+str(domain),os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR|os.O_NONBLOCK,0o600,dir_fd=locks)
 finally:os.close(locks)
 storage.check_file(lock)
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 digest=m.assets.verify()
 if context:require(digest==context['manifest'],'manifest/change')
 require(now()<min(start+35*SEC,hard-reserve),'preflight/timeout')
 spec=(sid,1,digest,partition,domain,start,os.getpid())
 trace=[[start,'limits',budget.ends.copy(),hard,reserve]]
 errors=[]
 port=Port(synthetic,trace)
 port.subreaper()
 port.sid=sid
 meta,job.records=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 rd,wr=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 parents={r:pair() for r in ROLES}
 direct={r:pair() for r in ROLES[:2]}
 sockets=sum([list(v) for v in [*parents.values(),*direct.values()]],[])
 pids={}
 links={}
 done=set()
 closed=set()
 verifier=None
 stage=0
 receipt=None
 ack=False
 sent=set()
 # Chỉ so thứ tự của cùng collector. Không chờ socket để bắt đầu thu hồi.
 positions={}
 def fail(x,position=None):
  msg=reason(x)
  if msg in errors:return
  if position is not None:
   positions[msg]=position
   for i,other in enumerate(errors):
    if positions.get(other,-1)>position:
     errors.insert(i,msg)
     return
  errors.append(msg)
 def read_errors():
  try:raw=os.read(rd,65536)
  except BlockingIOError:return
  for record in raw.split(b'\n'):
   if not record:continue
   tag,_,body=record.partition(b' ')
   position=int(tag) if tag.isdigit() and len(tag)<=20 else None
   line=body.decode(errors='replace')
   trace.append([now(),'failure',line,position])
   fail(line,position)
 def child(role,link):
  os.close(rd)
  os.close(lock)
  signal.signal(signal.SIGINT,signal.SIG_DFL)
  ch={r:s[1] if role=='collector' else s[0] for r,s in direct.items() if role in (r,'collector')}
  keep=[parents[role][1],*ch.values()]
  for sock in sockets:
   if sock not in keep:sock.close()
  if phased and role!='collector':
   b=job.create(role,spec)
   job.opened=b
   from handoff import Handoff
   from host import endpoint
   b.handoff=Handoff() if role=='server' else None
   b.open(b.handoff)
   while now()<deadline():
    data=b.info()
    if data and (synthetic or endpoint(role,data,partition,domain)):break
    time.sleep(.005)
   else:raise TimeoutError('owner/start')
   link.send('local',data)
  job.process(role,spec,ch,link,wr)
 def launch(role):
  pid=os.fork()
  if pid==0:
   link=None
   try:
    storage.enter(job.home,job.pin)
    require(dict(os.environ)==storage.environment(job.home),'owner/env')
    receipts.emit(job.records,receipts.describe(role,sid))
    if role=='observer':
     for sock in sockets:sock.close()
     os.close(rd)
     os.close(lock)
     stream.run()
    elif role=='verify':
     os.close(rd)
     os.close(lock)
     job.verify(root,receipt,spec)
    else:
     link=Channel(parents[role][1],sid,spec[-1])
     child(role,link)
   except BaseException as e:
    pos=link.tx if role=='collector' and link else None
    report(wr,e,pos)
    for note in getattr(e,'__notes__',()):report(wr,note,pos)
    receipts.emit(job.records,dict(exception=type(e).__name__,category='manager/rejected' if str(e)=='session/failed' else
                             'verification' if role=='verify' else 'child/exception',role=role,pid=os.getpid(),at=now()))
    os._exit(getattr(e,'stop_code',83))
   os._exit(0)
  pids[role]=pid
  if not synthetic and role!='observer':
   job.registry.send(role,'register',[pid,os.getpid(),identity(pid)[1]])
  try:
   if same_image(pid):
    port.images.add(pid)
    trace.append([now(),'image',pid,identity(pid)[1]])
  except (FileNotFoundError,ProcessLookupError):pass
  port.roles[pid]=role
  trace.append([now(),'spawn',role,pid])
  return pid
 def deadline():
  return min(hard-reserve,budget.ends[stage],budget.ends[4]-reserve)
 def progress(k,x,n,rec):
  if k=='stage':
   require(type(x) is int and x==n+1 and x<=4,'stage')
   return x,rec
  require(n==4 and rec is None and isinstance(x,dict),'receipt/ambiguous')
  return n,x
 def message(role):
  nonlocal stage,receipt,hard
  try:k,x=links[role].recv()
  except EOFError:
   read_errors()
   closed.add(role)
   if role not in done:
    # Không công nhận EOF. Nhường một khoảng hữu hạn để đọc nguyên nhân
    # từ ống lỗi riêng nếu send vừa bị từ chối.
    select.select([rd],[],[],max(0,min(.02,(deadline()-now())/SEC)))
    read_errors()
    raise EOFError('disconnect/'+role)
   return
  t=now()
  trace.append([t,role,k,x])
  if k=='failure':
   require(role=='collector' and type(x) is str and x,'failure/protocol')
   fail(x)
   return
  require(t<deadline(),'timeout')
  require(role not in done,'after/done')
  if k=='done':
   require(x==role and (role!='collector' or receipt is not None),'missing')
   done.add(role)
  elif role=='collector' and k in ('stage','receipt'):
   try:stage,receipt=progress(k,x,stage,receipt)
   except ValueError as e:
    fail(e,links[role].rx-1)
    raise
   if k=='stage':
    budget.enter(stage,t)
    if context and stage<4:require(os.write(context['updates'],min(hard,budget.ends[stage]).to_bytes(8,'big'))==8,'outer/deadline')
    if stage==4:
     hard=min(hard,budget.ends[4])
     # Giữ hai giây cuối cho thu hồi của tiến trình ngoài, trong trần 90 s.
     if context:require(os.write(context['updates'],(hard-2*SEC).to_bytes(8,'big'))==8,'outer/deadline')
    trace.append([t,'deadline',stage,deadline(),hard])
  else:raise ValueError('protocol')
 stream=None
 history=[]
 ending=False
 phased=hasattr(job,'passive')
 try:
  if phased:
   from phases import Phases
   from passive import Stream,validate
   stream=Stream(job.passive(spec),spec)
   stream.peer=launch('observer')
   stream.server.close()
   require(stream.receive(deadline())==b'ready','observer/start')
   job.phases=Phases(spec,stream)
   job.phases.sample('empty')
   trace.append([now(),'witness',job.phases.log[-1]])
  for r in ROLES:
   links[r]=Channel(parents[r][0],sid,launch(r))
   parents[r][1].close()
   if phased and r!='collector':
    k,data=links[r].recv(deadline())
    require(k=='local','phase/bind')
    rows=port.census()
    require(set(rows)==set(pids.values()),'phase/ancestry')
    job.phases.sample('added/'+r,{r:data},{r:(pids[r],*port.seen[pids[r]])})
    trace.append([now(),'witness',job.phases.log[-1]])
  for a,b in direct.values():a.close();b.close()
  for a,b in parents.values():b.close()
  rows=port.census()
  require(set(rows)==set(pids.values()),'owner set')
  pins={r:(pid,*port.seen[pid]) for r,pid in pids.items() if r in ROLES}
  for link in links.values():link.send('bind',pins)
  while not errors:
   read_errors()
   if errors:break
   require(now()<deadline(),'timeout')
   ready=select.select([rd]+[v.sock for r,v in links.items() if r not in closed],[],[],.002)[0]
   read_errors()
   if errors:break
   for role,l in links.items():
    if l.sock in ready:message(role)
   rows=port.census()
   port.exit_reap(rows)
   read_errors()
   for pid,code in port.exits.items():
    if code:fail('exit/'+str(code))
   require(set(port.seen)<=set(pids.values()),'unexpected descendant')
   if errors:break
   if phased and not ending:require(stream.peer not in port.exits,'observer/lost')
   if len(closed)==3 and not (set(rows)-({stream.peer} if phased and not ending else set())):
    require(set(port.exits)==set(pids.values())-({stream.peer} if phased and not ending else set()) and done==set(ROLES) and receipt,'residue')
    if verifier is None:
     verifier=launch('verify')
     continue
    require(phased,'phase/unavailable')
    if not ending:
     shot=stream.snapshot('residue')
     require(shot and not shot['rows'] and not shot.get('processes') and not shot.get('scene')
             and not shot.get('nodes') and 0<=now()-shot['at']<=40*MS,'phase/residue')
     trace.append([now(),'witness',shot])
     history=stream.records()
     trace.append([now(),'max_gap_ns',validate(history,spec)])
     ending=True
     continue
    require(not port.census() and now()<deadline(),'timeout')
    ack=True
    break
 except BaseException as e:
  read_errors()
  fail(e)
 finally:
  if not ack:
   # Mỗi mức chỉ một lần trên từng identity, quét lại cả con đã đổi nhóm.
   until=min(hard-tail,now()+reserve)
   quantum=max(1,(until-now())//4)
   origin=now()
   if context:os.write(context['updates'],min(hard-(250*MS if cap else 2*SEC),origin+13*SEC).to_bytes(8,'big'))
   trace.append([origin,'recovery',until,quantum])
   while now()<until:
    try:
     read_errors()
     rows=port.census()
     port.exit_reap(rows)
     if not rows:break
     # Giữ observer qua drain và flush, chỉ đóng sau các owner.
     if stream and not ending and set(rows)=={stream.peer} and stream.peer not in port.exits:
      ending=True
      try:stream.client.send(b'residue')
      except OSError:pass
     level=min(3,(now()-origin)//quantum)
     if level:
      sig=LEVELS[level-1]
      for pid in rows:
       if pid in port.exits or (pid,sig) in sent:continue
       if stream and pid==stream.peer and (level<3 or now()<until-60*MS):continue
       sent.add((pid,sig))
       try:
        port.send(pid,port.seen[pid],sig,until)
        if level>1:fail('escalation/'+sig.name)
       except Exception as e:
        fail(e)
        trace.append([now(),'SEND_FAILED',pid,int(sig),reason(e)])
    except Exception as e:fail(e)
    time.sleep(.002)
   # Ghi cả gói đã giao nhưng phía gửi báo không rõ kết quả.
   # Không nâng trạng thái hoặc kéo dài hạn khi đã thất bại.
   # Chỉ kiểm thứ tự trên bản sao. Không xác nhận receipt hoặc cập nhật hạn.
   n,rec=stage,receipt
   for role,l in links.items():
    if role in closed:continue
    for _ in range(12):
     if now()>=hard:break
     try:
      k,v=l.recv()
      trace.append([now(),role,'unconfirmed',k,v])
      if k=='failure':fail(v,l.rx-1 if role=='collector' else None)
      elif role=='collector' and k in ('stage','receipt'):
       try:n,rec=progress(k,v,n,rec)
       except ValueError as e:
        trace.append([now(),'diagnostic',l.rx-1,reason(e)])
        fail(e,l.rx-1)
     except (BlockingIOError,EOFError):break
     except Exception as e:
      fail(e)
      break
  read_errors()
  for pid,code in port.exits.items():
   if code:fail('exit/'+str(code))
  residue=None
  try:
   residue=port.census()
   require(not residue and set(port.seen)==set(port.exits),'residue')
   if ack:require(set(port.exits)==set(pids.values()) and len(closed)==3,'protocol')
  except Exception as e:fail(e)
  trace.append([now(),'residue',residue])
  if stream:
   if not history:history=stream.records()
   stream.client.close()
   stream.log.close()
  records=receipts.read_pipe(meta)
  os.close(meta)
  os.close(job.records)
  owners={x['pid']:x for x in records if 'exe' in x}
  if len(owners)!=sum('exe' in x for x in records) or set(owners)!=set(port.seen):fail('OWNERSHIP_UNVERIFIED')
  for pid in port.seen:
   item=owners.get(pid)
   if item and pid in port.roles and item['parent']!=os.getpid():fail('OWNERSHIP_UNVERIFIED')
   if not item or (item['session'],item['birth'],item['uid'],item['role'])!=(sid,port.seen[pid][0],os.getuid(),port.roles.get(pid,'descendant')):
    fail('OWNERSHIP_UNVERIFIED')
  hashes=[x['manager'] for x in records if 'manager' in x and x['pid']==pids.get('collector')]
  manager_hash=hashes[0] if len(hashes)==1 else None
  if ack and set(port.seen)!=port.images:fail('executable/unverified')
  if ack and not manager_hash:fail('manager/unconfirmed')
  causes={}
  for pid,code in port.exits.items():
   detail=None
   if code in (81,82) and manager_hash and pid==pids.get('collector'):
    try:
     raw=storage.load(root/'manager.json')
     v=m.parse(raw)
     w=v['receipt']
     require(m.sha(raw)==manager_hash and (w['session'],w['manifest'],w['kind'],w['epoch'])==(sid,digest,job.kind,1)
       and owners[pid]['role']=='collector' and owners[pid]['birth']==port.seen[pid][0] and owners[pid]['session']==sid
       and isinstance(v['errors'],list) and isinstance(w.get('accounting'),dict),'exit/detail')
     detail=v
    except Exception:fail('exit/detail')
   category=classify(code,port.roles.get(pid),detail)
   if category:trace.append([now(),'exit_class',pid,code,category])
   if code==82:causes[pid]=category
  import sys
  from contracts import sha
  if any(row['env']!=sha(m.dump(storage.environment(job.home))) or row['argv']!=sha(Path('/proc/self/cmdline').read_bytes())
         for row in owners.values()):fail('owner/binding')
  if any(row['exe']!=sha(Path(sys.executable).read_bytes()) for row in owners.values()):fail('executable')
  port.owner.close()
  for sock in sockets:sock.close()
  for fd in (rd,wr,lock):os.close(fd)
  if now()>=hard:fail('hard timeout')
  completed=now()
  if completed>=deadline():fail('timeout')
  if 'timeout' in errors:trace.append([completed,'TIMEOUT',stage])
  ack=ack and not errors and completed<hard
  trace.append([completed,'ACK',ack])
 return dict(session=sid,domain=domain,partition=partition,start=start,end=now(),hard=hard,reserve=reserve,
             ACK=ack,observations=history,records=records,exit82=causes,manager_hash=manager_hash,receipt=receipt,errors=errors,first=next(iter(errors),None),trace=trace,
             exits=port.exits,residue=residue,kind=job.kind,owners=pids)
