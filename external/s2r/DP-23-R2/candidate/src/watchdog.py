"""Giám sát từ tiến trình cha. Không tự cấp quyền phát tín hiệu."""
from pathlib import Path
import os,ctypes,signal
from guards import SEC,integer,require
class Deadline:
 def __init__(self,start):
  self.start=self.last=integer(start)
  self.ends=[start+i*SEC for i in (35,65,70,75,90)]
 def enter(self,n,t):
  self.check(n,t)
  self.ends[n]=min(self.ends[n],t+(35,30,5,5,15)[n]*SEC)
 def check(self,n,t):
  require(self.last<=integer(t)<self.ends[n],'timeout')
  self.last=t

class Ownership:
 """Chỉ nhận hậu duệ của chủ phiên chuyên dụng đã là subreaper."""
 def __init__(self,root,uid):
  self.root,self.uid=root,uid
  self.handles={}
 def validate(self,rows):
  ids=set()
  for pid,(ppid,uid,start,fd,fdpid) in rows.items():
   require(pid>1 and pid!=self.root and uid==self.uid and start>0 and fd>=0
           and fdpid==pid and fd not in ids,'pidfd')
   ids.add(fd)
   seen={pid}
   while ppid!=self.root:
    require(ppid in rows and ppid not in seen,'ancestry')
    seen.add(ppid)
    ppid=rows[ppid][0]
 def census(self):
  # Cần tiến trình giám sát riêng, không áp dụng lên tiến trình làm việc hiện tại.
  flag=ctypes.c_int()
  require(os.getpid()==self.root and os.getuid()==self.uid and
          ctypes.CDLL(None).prctl(37,ctypes.byref(flag),0,0,0)==0 and flag.value==1,'subreaper')
  rows={}
  new={}
  def identity(pid):
   p=Path('/proc')/str(pid)
   fields=(p/'stat').read_text().rsplit(')',1)[1].split()
   return int(fields[1]),p.stat().st_uid,int(fields[19])
  def visit(parent):
   tasks=list((Path('/proc')/str(parent)/'task').iterdir())
   require(tasks,'threads')
   for task in tasks:
    for child in (task/'children').read_text().split():
     pid=int(child)
     require(pid not in rows,'duplicate pid')
     first=identity(pid)
     if pid in self.handles:
      birth,fd=self.handles[pid]
      require(first[2]==birth,'reuse')
     else:
      fd=os.pidfd_open(pid)
      new[pid]=(first[2],fd)
     rows[pid]=(*first,fd,-1)
     target=int(next(x.split()[1] for x in Path('/proc/self/fdinfo',str(fd)).read_text().splitlines() if x.startswith('Pid:')))
     require(identity(pid)==first and first[0]==parent,'reuse')
     rows[pid]=(*first,fd,target)
     visit(pid)
  try:
   visit(self.root)
   self.validate(rows)
   self.handles.update(new)
   return rows
  except BaseException:
   for _,fd in new.values():os.close(fd)
   raise

 def close(self):
  for _,fd in self.handles.values():os.close(fd)
  self.handles.clear()

class Watchdog:
 def __init__(self,port,start,root,uid):
  self.port=port
  self.owner=Ownership(root,uid)
  self.limit=Deadline(start)
  self.history=[]
  self.failures=[]
  self.known={}
  self.exits={}
  self.reaped=set()
  self.sent=set()
 def fail(self,e):
  self.failures.append(str(e) or type(e).__name__)
 def scan(self):
  require(self.port.subreaper() is True,'subreaper')
  rows=self.port.census()
  self.owner.validate(rows)
  for pid,(_,uid,start,fd,target) in rows.items():
   key=(start,fd)
   require(self.known.setdefault(pid,key)==key and pid not in self.reaped,'reuse')
  if not self.history or self.history[-1]!=('census',rows):self.history.append(('census',rows))
  return rows
 def stop(self,pid,signum):
  try:
   self.limit.check(4,self.port.now())
   rows=self.scan()
   require(pid in rows and (pid,signum) not in self.sent,'ownership')
   self.sent.add((pid,signum))
   if signum!=signal.SIGINT:self.fail('escalation')
   require(self.port.send(rows[pid][3],signum) is True,'send')
   self.history.append(('DISPATCHED',pid,int(signum)))
  except Exception as e:
   self.history.append(('SEND_FAILED',pid,type(e).__name__,str(e)))
   self.fail(e)
 def finish(self,receipt):
  try:
   self.limit.check(4,self.port.now())
   for pid,(birth,fd) in self.known.items():
    try:
     exit_status,reaped=self.port.exit_reap(fd,birth,self.limit.ends[4])
    except Exception as e:
     self.fail(e)
     self.history.append(('exit_failed',pid,str(e)))
     continue
    self.history.append(('exit',pid,exit_status))
    self.exits[pid]=exit_status
    if type(exit_status)!=int or exit_status!=0:self.fail('exit/'+str(exit_status))
    self.history.append(('reap',pid,reaped))
    if reaped is True:self.reaped.add(pid)
    else:self.fail('reap')
   require(not self.scan() and self.known and self.reaped==set(self.known),'residue')
   require(receipt and all(receipt.get(k) is True for k in
     ('drain','flush','fsync','readback','detached','clean','window','observed')),'receipt')
   require(not self.failures,'prior failure')
   if self.port.ack(receipt,self.limit.ends[4]) is not True:
    self.fail('ACK')
   else:
    require(not self.scan(),'residue')
   self.limit.check(4,self.port.now())
  except Exception as e:self.fail(e)
  self.history.append(('ACK',not self.failures))
  return not self.failures

class StopReported(Exception):
 """Lỗi phía phiên đã có trong danh sách của giám sát."""

class External:
 """Vòng giám sát ở ngoài phiên, nhận sự kiện qua cổng độc lập.
 Cổng phải tôn trọng mốc tuyệt đối, không được tự tạo quyền tín hiệu.
 """
 def __init__(self,watch):
  self.watch=watch
 def supervise(self):
  w=self.watch
  p=w.port
  stage=0
  receipt=None
  try:
   require(w.scan(),'empty')
   while True:
    t=p.now()
    w.limit.check(stage,t)
    until=min(w.limit.ends[stage],t+40_000_000)
    event=p.wait_event(until)
    # Giữ nguyên lỗi đã nhận trước các kiểm tra sau khi nhận.
    reported=(isinstance(event,(list,tuple)) and len(event)==2 and event[0]=='failure'
              and isinstance(event[1],str) and bool(event[1]))
    if reported:w.fail(event[1])
    now=p.now()
    require(t<=now<=until and (event or now>t),'monitor')
    w.limit.check(stage,now)
    w.scan()
    if event is None:continue
    code,data=event
    if reported:raise StopReported()
    if code=='receipt':
     require(stage==4,'premature')
     require(p.verify_receipt(data,w.limit.ends[4]) is True,'unverified receipt')
     receipt=data
     break
    require(code=='stage' and data==stage+1 and data<=4,'stage')
    stage=data
    w.limit.enter(stage,now)
  except Exception as e:
   if not isinstance(e,StopReported):w.fail(e)
   # Mỗi mức chỉ một lần. Trần tuyệt đối không thay đổi.
   end=min(w.limit.ends[4],p.now()+15*SEC)
   w.limit.ends[4]=end
   for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGKILL):
    try:
     rows=w.scan()
     if not rows or p.now()>=end:break
     for pid in rows:
      w.stop(pid,sig)
     p.wait_exit(min(end,p.now()+4*SEC))
    except Exception as err:
     w.fail(err)
     break
  return w.finish(receipt)

class SessionLink:
 """Phía phiên chỉ chuyển bằng chứng. Chỉ phía cha quyết định ACK."""
 def __init__(self,port,start):
  self.port=port
  self.limit=Deadline(start)
  self.failures=[]
  self.history=[]
  self.known={}
  self.failure_sent=False
 def scan(self):
  rows=self.port.snapshot()
  for pid,(_,_,birth,fd,target) in rows.items():
   require(pid==target and self.known.setdefault(pid,(birth,fd))==(birth,fd),'reuse')
  return rows
 def failure(self):
  if self.failure_sent:return
  self.failure_sent=True
  self.history.append(('submitting','failure'))
  try:
   require(self.port.emit('failure',self.failures[0]) is True,'notify/failure')
   self.history.append(('submitted','failure'))
  except Exception as e:
   self.failures.append(str(e) or type(e).__name__)
   self.history.append(('failed','failure'))
 def notify(self,n):
  if self.failures:
   self.failure()
   return
  require(self.port.emit('stage',n) is True,'notify')
 def finish(self,receipt):
  if self.failures:
   self.failure()
   return False
  try:
   event=('receipt',receipt)
   require(self.port.emit(*event) is True,'notify')
   self.history.append(('submitted',event[0]))
  except Exception as e:
   self.failures.append(str(e) or type(e).__name__)
   self.failure()
  # Việc chuyển biên nhận không phải xác nhận toàn phiên.
  return False

def external_entry(port,start,root,uid):
 w=Watchdog(port,start,root,uid)
 ok=External(w).supervise()
 return dict(ok=ok,first=next(iter(w.failures),None),errors=w.failures,watchdog=w.history)
