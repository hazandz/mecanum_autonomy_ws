"""Giao dịch dùng chung, quyền Live bị khóa riêng."""
import socket,os,time,uuid,select,signal,sys,fcntl
from pathlib import Path
import manager as m
import storage as st,receipts,bindings
from storage import ZONE,load,save,session
from contracts import sha,parse,dump
from supervisor import Port,supervise,reason
from host import identity
from guards import SEC
from channel import now
from wire import require

# Không nhận quyền từ môi trường, tham số dòng lệnh hoặc packet tự khai.
LIVE_AUTHORITY=None
LIVE_ROOT=st.BASE/'LIVE'
def binding(live=False):
 c=m.assets.C
 require(c==st.BASE/'candidate','RUNTIME_NOT_APPROVED')
 paths=[*sorted((c/'src').glob('*.py')),*sorted((m.assets.REF/'r1/src').glob('*.py')),
        c/'checks/processes.py',c/'simtest/ipc.so',*sorted((m.assets.REF/'fixture/SYNTHETIC').iterdir())]
 require(len(list((m.assets.REF/'fixture/SYNTHETIC').iterdir()))==230,'fixtures')
 if live:
  paths=[*sorted((c/'src').glob('*.py')),*sorted((c/'src').glob('*.cpp')),*sorted((m.assets.REF/'r1/src').glob('*.py'))]
 bindings.check(bindings.LINK,bindings.LINK_DIGEST)
 paths.append(bindings.LINK)
 for p in paths:
  s=p.lstat()
  require(p.resolve()==p and s.st_uid==os.getuid() and s.st_nlink==1 and not s.st_mode&0o077,'binding/path')
 bindings.startup(m.assets.MAN.read_bytes(),m.assets.STARTUP_HASH,live)
 return dict(manifest=m.assets.verify(),exe=sha(Path('/proc/self/exe').read_bytes()),
  mapping={n:sha((m.assets.REF/'r1/src'/n).read_bytes()) for n in ('compare.py','wire.py')},
  quota=st.QUOTA,limits=st.LIMITS,code=sha(dump({str(p):sha(m.assets.ct.read(p.parent,p.name)) for p in paths})))

def schema(key,links,live=False):
 require(uuid.UUID(key).version==4 and str(uuid.UUID(key))==key,'packet/id')
 zone=LIVE_ROOT if live else ZONE
 return dict(schema='dp23.packet/1',id=key,mode='LIVE' if live else 'SYNTHETIC',approved=live,capacity=1,
             consumed=False,launches=0,retry=False,
             binding=links,output=str(zone/'sessions'),contract='B2_GOAL_SETTLE_V1')

def read(key,digest,live=False):
 zone=LIVE_ROOT if live else ZONE
 p=zone/'packets'/(key+'.json')
 require(str(uuid.UUID(key))==key and p.parent==zone/'packets','packet/path')
 data=load(p)
 require(sha(data)==digest and load(p.with_suffix('.sha256'))==digest.encode(),'packet/hash')
 v=parse(data)
 require(data==dump(schema(key,binding(live),live)),'packet/schema or binding')
 return v

def monitor(pid,end,trace,updates=None,role="transaction",sid=None,synthetic=True,hard=None):
 # Con trực tiếp của tiến trình chuyên dụng. Bắt cả hậu duệ được nhận nuôi.
 par,birth,_=identity(pid)
 fd=os.pidfd_open(pid)
 require(identity(pid)[:2]==(par,birth) and par==os.getpid(),'ownership')
 trace.append([now(),'pin',pid,par,os.getuid(),birth,fd])
 ceiling=end
 phase=0
 if updates is not None:end=min(ceiling,hard[0] if hard else ceiling)
 while True:
  ready=select.select([fd]+([updates] if updates is not None else []),[],[],max(0,(end-now())/SEC))[0]
  timeout=not ready or now()>=end
  if timeout or fd in ready:break
  raw=os.read(updates,8)
  if not raw:updates=None
  else:
   require(len(raw)==8,'deadline/update')
   end=min(ceiling,int.from_bytes(raw,'big'))
   phase=min(phase+1,4)
   trace.append([now(),'deadline',end,phase])
 if not timeout:
  expected=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG|os.WNOWAIT)
  if role=='terminal' and expected and expected.si_pid==pid and expected.si_uid==os.getuid():
   trace.append([now(),'exit',pid,expected.si_status if expected.si_code==os.CLD_EXITED else -expected.si_status])
  info=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG)
  require(expected==info,'reap/status')
  require(info and info.si_pid==pid and info.si_uid==os.getuid(),'reap')
  code=info.si_status if info.si_code==os.CLD_EXITED else -info.si_status
  trace.append([now(),'reap',pid,code])
 os.close(fd)
 p=Port(synthetic,trace)
 p.sid=sid
 p.roles[pid]=role
 if timeout:trace.append([now(),'TIMEOUT',pid,phase])
 until=min(end+2*SEC,now()+2*SEC,hard[1] if hard else end+2*SEC)
 sent=set()
 while now()<until:
  rows=p.census()
  if not rows:break
  p.exit_reap(rows)
  for child in rows:
   if child in p.exits or child in sent:continue
   if child==pid:require(p.seen[pid][0]==birth,'ownership')
   try:p.send(child,p.seen[child],signal.SIGKILL,until)
   except Exception as e:trace.append([now(),'SEND_FAILED',child,reason(e)])
   sent.add(child)
  time.sleep(.003)
 residue=p.census()
 p.owner.close()
 trace.append([now(),'residue',residue])
 require(not residue and not p.seen and not timeout,'TIMEOUT' if timeout else 'CLEANUP_UNKNOWN')
 return code

def verify_session(r,ctx):
 require(r['session']==ctx['session'] and r['domain']==ctx['domain'] and
         r['partition']=='dp15_'+ctx['session'].replace('-','') and r['kind']==ctx['mode']
         and r['start']==ctx['start'] and r['end']<r['hard']<=ctx['end'],'supervisor/binding')
 require(set(r['exits'])=={str(e[2]) for e in r['trace'] if e[1]=='reap'}
         and r['residue']=={},'cleanup/incomplete')

def verify_result(r,ctx,root):
 verify_session(r,ctx)
 require(r['ACK'] is True and not r['errors'] and r['residue']=={},'supervisor/failure')
 require(set(r['owners'])=={'server','bridge','collector','verify','observer'} and
         {str(v):0 for v in r['owners'].values()}==r['exits'] and len(r['exits'])==5,'owners')
 for event in ('exit','reap'):
  require(sorted(e[2] for e in r['trace'] if e[1]==event)==sorted(r['owners'].values()),event)
 require(not any(e[1]=='DISPATCHED' for e in r['trace']),'signal')
 receipt=r['receipt']
 require(receipt['session']==ctx['session'] and receipt['manifest']==ctx['manifest'] and
         receipt['kind']==ctx['mode'] and receipt['epoch']==1,'writer/binding')
 w=root/'writer'
 require(set(receipt['files'])=={'raw.ndjson','trace.json','events.json','comparison.ndjson'},'writer/files')
 for k,h in receipt['files'].items():require(sha(load(w/k))==h,'writer/'+k)
 data=load(w/'manager.json')
 v=parse(data)
 require(v['receipt']==receipt and not v['errors'],'manager')
 from phases import ORDER
 sequence=[x['phase'] for x in v['witness']]
 require(sequence.count('window')>0 and sequence==ORDER[:4]+['window']*sequence.count('window')+ORDER[5:],'witness')
 require([e[2] for e in r['trace'] if e[1]=='witness'][:3]==v['witness'][:3],'witness/start')
 from passive import validate
 validate(r['observations'],(ctx['session'],1,ctx['manifest'],r['partition'],r['domain']))
 require([x for x in r['observations'] if x['phase'] not in ('tick','residue')]==v['witness'],'witness/chain')
 require(receipt['accounting']['complete'] and receipt['drain'] and v['post'],'drain')
 require(len(v['post'])==len(v['post_payload']),'post/count')
 if ctx['mode']=='LIVE':
  effective=dict(v['effective'],observer=r['observations'][0]['observer'])
  for role in ('observer','server','bridge','collector'):
   bindings.compare(effective[role],role,r['owners'][role],ctx['executable'],
    bindings.expected_env(root,ctx['domain'],r['partition']),bindings.required(role))
 phases=dict(v['phases'])
 require(phases['anchor']<ctx['start']+35*SEC and phases['capture']-phases['stable']<30*SEC,'anchor/timeout')
 events=parse(load(w/'events.json'))
 bind=events['binding']
 require(all(bind['processes'][owner][0]==r['owners'][role] for role,owner in bind['owners'].items()),'owner')
 require(len(events['scans'])==receipt['callbacks'] and not events['dropped'] and not events['errors'],'callback')
 require(not bind['before_activation'],'early')
 for row in events['scans']:
  raw=bytes.fromhex(row['raw'])
  require(len(raw)==row['size'] and sha(raw)==row['sha256'],'payload')
 return sha(data)

def _transaction(start,updates,key,digest,domain,output,fault,entry,notify):
 end=start+(4 if fault=='timeout' else 90)*SEC
 live=entry is not None
 require(os.getuid()==1000,'preflight')
 trace=[]
 Port(not live,trace).subreaper()
 if live:
  from supervisor import LIVE_SIGNALS
  require(m.RUNTIME and LIVE_SIGNALS and LIVE_AUTHORITY is not None and not fault,'RUNTIME_NOT_APPROVED')
  key,digest,domain,freeze=LIVE_AUTHORITY
  require(sha((m.assets.C/'SHA256SUMS').read_bytes())==freeze,'freeze')
  bindings.startup(m.assets.MAN.read_bytes(),m.assets.STARTUP_HASH,True)
  for p,h in parse(bindings.LINK.read_bytes())['files'].items():bindings.check(p,h)
  for line in (m.assets.C/'SHA256SUMS').read_text().splitlines():
   require(sha(m.assets.ct.read(m.assets.C,line[66:]))==line[:64],'freeze/member')
  st.ZONE=LIVE_ROOT
  output=str(LIVE_ROOT/'sessions')
 else:
  require(not m.RUNTIME and st.ZONE==ZONE and end+10*SEC<28867343680591,'preflight')
 zone=st.ZONE
 require(type(domain)==int and 1<=domain<=100,'domain')
 require(output==str(st.directory(zone/'sessions')),'output')
 pkt=read(key,digest,live)
 require(pkt['approved'] is live and not pkt['consumed'] and pkt['capacity']==1,'rights')
 st.room(zone,st.QUOTA)
 state=zone/'state'/key
 if state.exists():raise FileExistsError('consumed')
 fd=st.folder(zone/'locks')
 try:mutex=os.open('exclusive',os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600,dir_fd=fd)
 finally:os.close(fd)
 st.check_file(mutex)
 try:fcntl.flock(mutex,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise FileExistsError('busy')
 if live:
  job=entry()
  require(job.kind=='LIVE','authority')
  job.authorized=True
 else:
  require(fault in ('','timeout','crash','writer','missing','corrupt','wrong','slow_ack','hang_ack','no_supervisor','bad_supervisor','preflight_hang','save_failure','term_missing','term_wrong','term_crash','term_late','term_io','term_inconsistent'),'test')
  if fault=='preflight_hang':
   os.write(updates,(now()+100000000).to_bytes(8,'big'))
   time.sleep(2)
   raise TimeoutError('preflight')
  sys.path.insert(0,str(m.assets.C/'checks'))
  from processes import Trial
  job=Trial({'timeout':'hang','writer':'writer','no_supervisor':'writer','bad_supervisor':'writer','save_failure':'writer'}.get(fault,'ok'))
  require(job.kind=='SYNTHETIC' and Path(sys.modules['processes'].__file__)==m.assets.C/'checks/processes.py','boundary')
 sid=str(uuid.uuid4())
 root=session(sid)
 require(not os.path.lexists(root) and now()<start+35*SEC,'preflight/path')
 ctx=dict(packet=key,sha256=digest,session=sid,domain=domain,start=start,end=end,
          manifest=pkt['binding']['manifest'],mode=job.kind,executable=pkt['binding']['exe'])
 # Giữ flock ở watchdog tới hết bước đọc lại ngoài cùng.
 socket.send_fds(notify,[dump(ctx)],[mutex])
 consumed=save(state,dump(ctx))
 if fault=='crash':os._exit(44)
 root,pin=st.reserve(sid)
 st.enter(root,pin)
 ctx.update(pin=list(pin),consume=consumed)
 # Con nhận tuple nội bộ. Dạng lưu trên đĩa dùng mảng JSON.
 require(read(key,digest,live)==pkt and sha(load(state))==consumed,'changed')
 require(now()<start+35*SEC,'preflight/timeout')
 launch=save(root/'launch.json',dump(ctx))
 require(now()<start+35*SEC,'launch/timeout')
 rd,wr=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 meta,info=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 pid=os.fork()
 if not pid:
  os.close(rd)
  receipts.emit(info,receipts.describe('supervisor',sid))
  try:
   r=supervise(job,4*SEC if fault=='timeout' else None,dict(ctx,pin=pin,updates=updates))
   if fault=='no_supervisor':os._exit(83)
   h=save(root/'supervisor.json',dump(dict(context=ctx,result=r)))
   if fault=='bad_supervisor':h='0'*64
   require(os.write(wr,h.encode())==64,'ack/short')
   os._exit(0 if r['ACK'] else 83)
  except BaseException as e:
   os.write(wr,('error/'+reason(e)).encode()[:500])
   os._exit(83)
 os.close(wr)
 try:
  code=monitor(pid,end-(350000000 if fault=='timeout' else 4*SEC),trace,role='supervisor',sid=sid,synthetic=not live,hard=(end,end-280000000))
  os.close(info)
  supervisor,=receipts.read_pipe(meta)
  require(supervisor['exe']==ctx['executable'] and supervisor['pid']==pid and supervisor['birth']==next(e[5] for e in trace if e[1]=='pin' and e[2]==pid),'supervisor/identity')
  trace.append([now(),'identity',supervisor])
  raw=os.read(rd,1024)
  os.close(rd)
  require(len(raw)==64,'supervisor/'+raw.decode(errors='replace'))
  data=load(root/'supervisor.json')
  require(sha(data).encode()==raw,'supervisor/hash')
  doc=parse(data)
  require(doc['context']==ctx,'supervisor/context')
  r=doc['result']
  verify_session(r,ctx)
 except Exception as e:
  evidence=receipts.evidence(root,ctx,None)
  partial=dict(context=ctx,status='EVIDENCE_INCOMPLETE',cause=reason(e),cleanup='CLEANUP_UNKNOWN',
               evidence=evidence,outer=trace,at=now())
  partial_hash=save(root/'incomplete.json',dump(partial))
  return dict(accepted=False,session=sid,error='EVIDENCE_INCOMPLETE',detail=reason(e),partial=partial_hash)
 failed=list(r['errors'])
 manager_hash=None
 try:
  verify_session(r,ctx)
  require(code==0,'supervisor/exit/'+str(code))
  require([row[3] for row in r['trace'] if row[1:3]==['collector','receipt']]==[r['receipt']]
          and not any(row[2:3]==['unconfirmed'] for row in r['trace']),'receipt/ambiguous')
  manager_hash=verify_result(r,ctx,root)
 except Exception as e:failed.append(reason(e))
 evidence=receipts.evidence(root,ctx,r['manager_hash'])
 failed.extend(evidence['errors'])
 failed.extend(evidence['issues'])
 if not failed:require(manager_hash==evidence['manager'] and evidence['writer']==r['receipt'],'evidence')
 deadline=min(end,r['hard'])
 cleanup=[x[1] for x in r['trace'] if x[1]=='recovery']
 if fault=="slow_ack":deadline=min(deadline,now()+100000000)
 if cleanup:deadline=min(deadline,next(x[0] for x in r['trace'] if x[1]=='recovery')+15*SEC)
 if not failed:
  manager=parse(load(root/'writer/manager.json'))
  deadline=min(deadline,dict(manager['phases'])['cleanup']+15*SEC)
 require(st.pin(root)==pin and sha(load(state))==consumed and sha(load(root/'launch.json'))==launch,'binding')
 if fault=='slow_ack':time.sleep(.12)
 if fault=='hang_ack':
  os.write(updates,(now()+200000000).to_bytes(8,'big'))
  time.sleep(4)
 if now()>=deadline:failed.append('TIMEOUT')
 shots=r.get('observations') or []
 last=shots[-1] if shots else None
 clean=bool(last and last['phase']=='residue' and not any(last.get(k) for k in ('rows','nodes','members','scene','processes')))
 detail=dict(residue_observed=bool(last and last['phase']=='residue'),topology_empty=clean,
             cleanup='CLEANUP_UNKNOWN' if failed or not clean else 'VERIFIED',
             accounting=(evidence['writer'] or {}).get('accounting'),
             status='EVIDENCE_INCOMPLETE' if evidence['issues'] else 'RECORDED')
 ack=dict(schema='dp23.ack/1',diagnosis=detail,context=ctx,launch=launch,supervisor_sha256=sha(data),
          supervisor_pid=pid,exit=code,reaped=True,outer=trace,residue={},deadline=deadline,
          writer=evidence['writer'],manager_sha256=evidence['manager'],evidence=evidence,
          inner_residue=r['residue'],exits=r['exits'],exit82=r['exit82'],errors=failed,first=next(iter(failed),None),
          requires_readback=True,prepared=now())
 pending=save(root/'pending.json',dump(ack))
 return dict(pending=pending,deadline=deadline,session=sid)

def finish(ctx,result,trace,fault,live):
 # Không công nhận pending là ACK. Chỉ tiến trình ghi cuối do watchdog sở hữu
 # mới nhận trace thu hồi transaction, kiểm lại dữ liệu và ghi readback.
 sid,key,digest=ctx['session'],ctx['packet'],ctx['sha256']
 zone=st.ZONE
 state=zone/'state'/key
 root=session(sid)
 if not root.exists():
  require(result.get('crash') or 'error' in result,'transaction/root')
  st.create(root)
 require(load(state)==dump(ctx),'transaction/state')
 deadline=min(ctx['end'],result.get('deadline',ctx['end']))
 outer=dict(context=ctx,trace=trace,transaction=result,at=now(),deadline=deadline)
 oh=save(root/'outer.json',dump(outer))
 if not result.get('pending'):
  save(root/'failure.json',dump(dict(outer=oh,status='EVIDENCE_INCOMPLETE',cleanup='CLEANUP_UNKNOWN',
       evidence=receipts.evidence(root,ctx,None),at=now())))
  return dict(result,status='EVIDENCE_INCOMPLETE',accepted=False)
 require(trace[-1][1:]==['residue',{}] and any(x[1]=='reap' and x[3]==0 for x in trace),'transaction/reap')
 pending=load(root/'pending.json')
 require(sha(pending)==result['pending'],'pending/hash')
 ack=parse(pending)
 require(ack['context']==dict(ctx,pin=list(st.pin(root)),consume=sha(load(state))) and
         sha(load(root/'launch.json'))==ack['launch'] and load(root/'launch.json')==dump(ack['context']),'outer/context')
 ctx=ack['context']
 pin=tuple(ctx['pin'])
 data=load(root/'supervisor.json')
 require(sha(data)==ack['supervisor_sha256'],'outer/supervisor')
 r=parse(data)['result']
 verify_session(r,ctx)
 failed=ack['errors']
 evidence=ack['evidence']
 manager_hash=ack['manager_sha256']
 require(load(root/'outer.json')==dump(outer) and receipts.evidence(root,ctx,r['manager_hash'])==evidence,'outer/evidence')
 pkt=read(key,digest,live)
 require(now()<deadline,'ACK/timeout')
 ack.update(watchdog=oh,transaction_reaped=True,recorded=now())
 encoded=dump(ack)
 path=root/'ACK.json'
 if fault=='save_failure':raise OSError('EVIDENCE_INCOMPLETE')
 if fault!='missing':
  save(path,b'{' if fault=='corrupt' else dump(dict(ack,context=dict(ctx,session=str(uuid.uuid4())))) if fault=='wrong' else encoded)
 save(root/'ACK.sha256',sha(encoded).encode())
 require(st.pin(root)==pin and sha(load(path)).encode()==load(root/'ACK.sha256')==sha(encoded).encode()
         and parse(load(path))==ack and sha(load(root/'supervisor.json'))==sha(data),'ACK/invalid')
 finish=now()
 require(finish<deadline,'ACK/timeout')
 require(sha(load(root/'supervisor.json'))==sha(data) and load(state)==dump({k:v for k,v in ctx.items() if k not in ('pin','consume')})
         and sha(load(root/'outer.json'))==oh and sha(load(root/'pending.json'))==result['pending'],'ack/binding')
 require(evidence==receipts.evidence(root,ctx,r['manager_hash']),'ack/changed')
 if not failed:require(manager_hash==verify_result(r,ctx,root),'ack/writer')
 finish=now()
 require(finish<deadline,'ACK/timeout')
 proof=dict(watchdog=oh,ack=sha(encoded),packet=key,session=sid,readback=finish,deadline=deadline,errors=failed)
 seal=save(root/'readback.json',dump(proof))
 require(now()<deadline,'ACK/seal/timeout')
 return dict(committed=now(),diagnosis=ack['diagnosis'],accepted=not failed,seal=seal,session=sid,first=ack['first'],deadline=deadline,readback=finish,ack=sha(encoded))


def run_authorized(entry):
 return _watch(None,None,None,None,'',entry)
def run(key,digest,domain,output,*,fault=''):
 return _watch(key,digest,domain,output,fault,None)
def _watch(key,digest,domain,output,fault,entry):
 t=now()
 live=entry is not None
 if not live:require(t+105*SEC<28867343680591,'job/deadline')
 else:
  require(LIVE_AUTHORITY is not None and m.RUNTIME,'RUNTIME_NOT_APPROVED')
  key,digest,domain,_=LIVE_AUTHORITY
  st.ZONE=LIVE_ROOT
 cap=t+(4 if fault=='timeout' else 90)*SEC
 reserve=250000000 if fault=='timeout' else 2*SEC
 trace=[]
 Port(not live,trace).subreaper()
 meta,info=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 a,b=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 u,v=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
 rx,tx=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
 pid=os.fork()
 if not pid:
  rx.close()
  os.close(a)
  os.close(u)
  receipts.emit(info,receipts.describe('transaction',key))
  try:out=_transaction(t,v,key,digest,domain,output,fault,entry,tx)
  except BaseException as e:
   out=dict(error=type(e).__name__,detail=reason(e),accepted=False,status='EVIDENCE_INCOMPLETE')
  raw=dump(out)
  os._exit(0 if len(raw)<=4096 and os.write(b,raw)==len(raw) else 84)
 tx.close()
 for fd in (b,v,info):os.close(fd)
 locks=[]
 try:
  try:
   code=monitor(pid,cap-reserve,trace,u,sid=key,synthetic=not live,hard=(t+35*SEC,cap-reserve//2))
   rec,=receipts.read_pipe(meta)
   require(rec['exe']==sha(Path('/proc/self/exe').read_bytes()) and rec['pid']==pid and rec['birth']==next(e[5] for e in trace if e[1]=='pin' and e[2]==pid),'transaction/identity')
   trace.insert(1,[rec['at'],'identity',rec])
   if code==44 and fault=='crash':result=dict(crash=44)
   else:
    require(code==0,'outer/exit')
    result=parse(os.read(a,4096))
  except Exception as e:
   for item in receipts.read_pipe(meta):trace.insert(1,[item['at'],'identity',item])
   result=dict(accepted=False,error=reason(e),status='EVIDENCE_INCOMPLETE')
  if not select.select([rx],[],[],0)[0]:return dict(result,trace=trace,accepted=False)
  data,locks,flags,_=socket.recv_fds(rx,4096,1)
  if not data:return dict(result,trace=trace,accepted=False)
  ctx=parse(data)
  require(len(locks)==1 and not flags and ctx['packet']==key and ctx['start']==t and ctx['end']==cap and ctx['sha256']==digest,'outer/binding')
  st.check_file(locks[0])
  # I/O tách khỏi vòng giám sát. Kết quả chỉ có hiệu lực sau khi reap và kiểm hạn.
  reader,writer=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
  idread,idwrite=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
  worker=os.fork()
  if not worker:
   os.close(reader)
   os.close(idread)
   record=receipts.describe('terminal',ctx['session'])
   if fault=='term_wrong':record['birth']+=1
   if fault!='term_missing':receipts.emit(idwrite,record)
   os.close(idwrite)
   try:answer=finish(ctx,result,trace,fault,live)
   except BaseException as e:
    answer=dict(accepted=False,status='EVIDENCE_INCOMPLETE',error=type(e).__name__,detail=reason(e))
    try:
     home=session(ctx['session'])
     save(home/'failure.json',dump(dict(answer,transaction=result,trace=trace,at=now(),
          cleanup='CLEANUP_UNKNOWN',evidence=receipts.evidence(home,ctx,None))))
    except BaseException as err:answer['storage_error']=reason(err)
   if fault=='term_crash':os._exit(86)
   if fault=='term_inconsistent':answer['seal']='0'*64
   if fault=='term_late':time.sleep(8)
   raw=dump(answer)
   os._exit(0 if len(raw)<=4096 and os.write(writer,raw)==len(raw) else 84)
  os.close(writer)
  os.close(idwrite)
  audit=[]
  records=[]
  answer={}
  verified=False
  try:
   limit=min(cap,result.get('deadline',cap)) if fault!='slow_ack' else cap
   if fault=='term_late':limit=min(limit,t+5*SEC)
   require(monitor(worker,limit-50000000,audit,role='terminal',sid=ctx['session'],synthetic=not live,hard=(limit,limit))==0,'terminal/exit')
   answer=parse(os.read(reader,4096))
   require(now()<limit,'outer/deadline')
  except Exception as e:answer=dict(accepted=False,error=reason(e),status='EVIDENCE_INCOMPLETE')
  finally:os.close(reader)
  home=session(ctx['session'])
  try:
   records=receipts.read_pipe(idread)
   rec,=records
   _,_,who,parent,uid,birth,fd=audit[0]
   ref=receipts.describe('terminal',ctx['session'])
   ref.update(pid=worker,parent=os.getpid(),birth=birth,at=rec['at'])
   require(rec==ref and who==worker and parent==os.getpid() and uid==os.getuid()
           and rec['exe']==ctx['executable'] and fd>=0 and audit[0][1]=='pin'
           and t<=rec['at']<=audit[-1][0],'terminal/identity')
   require([x[1] for x in audit]==['pin','exit','reap','census','residue']
           and audit[3][2]=={} and audit[1][2:]==audit[2][2:]==[worker,0]
           and audit[1][0]<=audit[2][0]<=audit[3][0]<=audit[4][0]
           and audit[-1][2]=={} and rec['at']<=audit[1][0],'terminal/reap')
   verified=True
  except Exception as e:
   answer=dict(accepted=False,status='EVIDENCE_INCOMPLETE',error=reason(e),worker_result=answer)
  finally:os.close(idread)
  limit=min(limit,result.get('deadline',cap))
  return closure(ctx,home,result,trace,audit,records,verified,answer,limit,fault)
 finally:
  rx.close()
  for fd in [a,u,meta,*locks]:os.close(fd)


def closure(ctx,home,result,trace,audit,records,verified,answer,limit,fault):
 # ACK.json và readback.json là biên nhận trung gian. Watchdog còn giữ flock.
 # Chỉ xác nhận sau khi lưu, đồng bộ và đọc lại hồ sơ sau reap cuối.
 hashes={}
 state=st.ZONE/'state'/ctx['packet']
 status='EVIDENCE_INCOMPLETE'
 try:
  require(load(state)==dump(ctx),'final/state')
  hashes['consume']=sha(load(state))
  for name in ('launch.json','outer.json','pending.json','supervisor.json','incomplete.json',
               'failure.json','ACK.json','ACK.sha256','readback.json','writer/manager.json'):
   if os.path.lexists(home/name):hashes[name]=sha(load(home/name))
  if verified and 'ack' in answer:
   ack=parse(load(home/'ACK.json'))
   seal=parse(load(home/'readback.json'))
   outer=parse(load(home/'outer.json'))
   require(outer['context']==ctx and outer['trace']==parse(dump(trace)) and outer['transaction']==result,
           'final/outer')
   require(ack['context']==dict(ctx,consume=hashes['consume'],pin=list(st.pin(home)))
           and ack['context']==parse(load(home/'launch.json')) and hashes['launch.json']==ack['launch']
           and hashes['pending.json']==result['pending'] and hashes['supervisor.json']==ack['supervisor_sha256']
           and hashes['outer.json']==ack['watchdog']==seal['watchdog']
           and hashes['ACK.json']==load(home/'ACK.sha256').decode()==answer['ack']==seal['ack']
           and hashes['readback.json']==answer['seal'],'final/hash')
   require(ack==dict(parse(load(home/'pending.json')),watchdog=hashes['outer.json'],
            transaction_reaped=True,recorded=ack['recorded']) and
           seal==dict(watchdog=ack['watchdog'],ack=answer['ack'],session=ctx['session'],
                      packet=ctx['packet'],readback=answer['readback'],deadline=limit,errors=ack['errors'])
           and ack['first']==answer['first']==next(iter(ack['errors']),None)
           and answer['diagnosis']==ack['diagnosis'] and answer['accepted'] is (not ack['errors'])
           and answer['session']==ctx['session'] and ack['deadline']==limit==answer['deadline']
           and ack['prepared']<=outer['at']<=ack['recorded']<=seal['readback']<=answer['committed']
           <=audit[1][0]<=audit[-1][0]<limit,'final/binding')
   require(ack['evidence']==receipts.evidence(home,ack['context'],ack['manager_sha256']),'final/accounting')
   status='RECORDED'
  else:require(not answer.get('accepted'),'final/missing')
  finished=now()
  accepted=status=='RECORDED' and answer.get('accepted') is True
  doc=dict(context=ctx,trace=trace,terminal=audit,records=records,verified=verified,finished=finished,
           deadline=limit,files=hashes,result=answer,status=status,
           cleanup='VERIFIED' if accepted else 'CLEANUP_UNKNOWN')
  if fault=='term_io':raise OSError('final/io')
  h=save(home/'closure.json',dump(doc))
  require(load(home/'closure.json')==dump(doc) and sha(load(home/'closure.json'))==h,'final/readback')
  if status=='RECORDED':
   require(now()<limit,'final/timeout')
   final=dict(closure=h,session=ctx['session'],packet=ctx['packet'],deadline=limit,
              accepted=accepted,finished=finished,readback=now())
   key=save(home/'final.json',dump(final))
   require(sha(load(home/'final.json'))==key and sha(load(home/'closure.json'))==h
           and load(state)==dump(ctx) and now()<limit,'final/seal')
   confirmed=now()
   require(confirmed<limit,'final/late')
   return dict(answer,trace=trace,terminal=audit,finished=finished,closure=h,final=key,confirmed=confirmed)
  return dict(answer,accepted=False,trace=trace,terminal=audit,finished=finished,closure=h,status=status)
 except Exception as e:
  failed=dict(context=ctx,accepted=False,error=reason(e),trace=trace,terminal=audit,records=records,
              verified=verified,files=hashes,result=answer,finished=now(),deadline=limit,
              status='EVIDENCE_INCOMPLETE',cleanup='CLEANUP_UNKNOWN')
  try:failed['negative']=save(home/'closure-failure.json',dump(failed))
  except Exception as err:failed['storage_error']=reason(err)
  return failed
