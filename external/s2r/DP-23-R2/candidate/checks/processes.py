"""Chỉ chạy trong tiến trình thử riêng, không nhập middleware."""
import os,sys,ctypes as c,time,signal,select,json
from pathlib import Path
C=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(C/'src'))
import manager as m
from guards import WORLD,MS,SEC
from session_main import Integration
from supervisor import Port,supervise
from channel import now,report,Channel,pair
from contracts import dump
from watchdog import SessionLink
from wire import require
assert not m.RUNTIME and sys.flags.isolated and sys.dont_write_bytecode
def block():
 signal.signal(signal.SIGINT,signal.SIG_IGN)
 signal.signal(signal.SIGTERM,signal.SIG_IGN)
 time.sleep(8)
 os._exit(83)
class Graph:
 # Chỉ biên thử. Bảng endpoint thay đổi khi từng owner mở và đóng.
 def __init__(self,spec,case):
  import mmap
  self.spec,self.case=spec,case
  # Bảng thành viên miền thử tách khỏi dữ liệu graph.
  self.members={r:mmap.mmap(-1,256) for r in ('server','bridge','collector')}
  self.slots={r:mmap.mmap(-1,2048) for r in ('server','bridge','collector')}
 def register(self,role):
  # Lên danh sách từ biên thay thế khi mở, không dùng câu trả lời attest.
  pid=os.getpid()
  rows=[]
  if role=='server':
   rows=[[pid,'P','/b2/scan','sv','serverscan','gz.msgs.LaserScan','ipc-server'],
         [pid,'P','/clock','sv','serverclock','gz.msgs.Clock','ipc-server']]
  elif role=='bridge':
   rows=[[pid,'S','/b2/scan','br','bridgescan','gz.msgs.LaserScan','ipc-bridge'],
         [pid,'R','/scan','/','dp17_bridge','sensor_msgs/msg/LaserScan','31'*16],
         [pid,'S','/clock','br','bridgeclock','gz.msgs.Clock','ipc-bridge'],
         [pid,'R','/clock','/','dp17_bridge','rosgraph_msgs/msg/Clock','42'*16]]
  else:
   rows=[[pid,'S','/b2/scan','co','collectorscan','gz.msgs.LaserScan','ipc-collector'],
         [pid,'D','/scan','/','dp17_collector','sensor_msgs/msg/LaserScan','53'*16],
         [pid,'D','/clock','/','dp17_collector','rosgraph_msgs/msg/Clock','64'*16]]
  from host import identity
  self.members[role][:]=dump([pid,*identity(pid)[:2]]).ljust(256)
  self.slots[role][:]=dump([pid,rows,[list(WORLD),[1,2]] if role=='server' else []]).ljust(2048)
 def snapshot(self,phase):
  sid,_,_,part,domain,*_=self.spec
  rows=[]
  owners=[]
  scene=[]
  for role,slot in self.slots.items():
   raw=slot[:]
   if raw==bytes(2048):continue
   pid,items,entities=json.loads(raw)
   if not (self.case=='retained' and role=='bridge' and len(items)==1):owners.append(pid)
   rows.extend(items)
   if entities:scene=entities
  t=now()
  if self.case=='foreign' and phase=='empty':owners.append(-1)
  if self.case=='extra' and phase=='added/server':rows.append(rows[0])
  if self.case=='absent' and phase=='added/bridge':rows.pop(2)
  if self.case=='subscriber' and phase=='added/collector':rows[-1][-1]='de'*16
  if self.case=='stale' and phase=='window':t-=200*MS
  if self.case=='lost' and phase=='window':return None
  if self.case=='switch' and phase=='window':rows[1][4]='different'
  if self.case=='type' and phase=='window':rows[-1][-2]='wrong'
  if self.case=='outside' and phase=='tick' and rows:rows.append([-1,*rows[0][1:]])
  if self.case in ('ok','writer','type','outside','retained','foreign_pid','foreign_source','extra_entity','spoof','birth','no_inventory'):
   members={role:json.loads(slot[:]) for role,slot in self.members.items() if slot[:]!=bytes(256)}
   if phase=='window':
    if self.case=='foreign_pid':
     # PID tiến trình cha của Supervisor, ngoài tập con, không đọc hoặc gửi tín hiệu tới đó.
     from host import identity
     members['outside']=[identity(self.spec[-1])[0],self.spec[-1],1]
    if self.case=='foreign_source':rows.append([os.getpid(),'P','/other','sv','other','gz.msgs.Clock','ipc-server'])
    if self.case=='extra_entity':scene.append(['mecanum_b2'])
    if self.case=='spoof':rows[0][0]=members['bridge'][0]
    if self.case=='birth':members['bridge'][2]+=1
   from boundary import decode_graph
   # Mã hóa như DSO từ các endpoint hiện có ở biên thử.
   lines=[part+'\t'+str(domain),'N\t/dp23_observer']
   for role in ('bridge','collector'):
    if any(row[1] == ('R' if role=='bridge' else 'D') for row in rows):
     lines.append('N\t/dp17_'+role)
   lines.extend('\t'.join(row[1:]) for row in rows)
   shot=decode_graph(('\n'.join(lines)+'\n').encode(),sid,t)
   from host import identity
   # Không đọc tiến trình ngoài phiên. Chỉ tra PID trong danh sách con của Supervisor.
   parent=self.spec[-1]
   children=set(map(int,Path('/proc',str(parent),'task',str(parent),'children').read_text().split()))
   actual={r:[pid,*identity(pid)[:2]] for r,(pid,_,_) in members.items() if pid in children and pid!=os.getpid()}
   if self.case!='no_inventory':
    shot.update(members=members,actual=actual,scene=scene,owned=rows,processes=owners)
   return shot
  return dict(at=t,session=sid,partition=part,domain=domain,scene=scene,processes=owners,rows=rows)

class Boundary:
 kind='SYNTHETIC'
 def __init__(self,role,domain,part,case):
  self.role,self.domain,self.part,self.case=role,domain,part,case
  self.n=self.count=0
 def open(self,post):
  require((post is not None)==(self.role=='server'),'role')
  self.graph.register(self.role)
  if post:
   from boundary import Live
   import threading
   self.error_lock=threading.Lock()
   self.error=self.entities=None
   _,self.forward=m.callback(Live.forwarder(self,post))
   def relay(row):
    self.forward(*row[:4],(c.c_double*16)(*row[-1]))
    if self.error:raise self.error
   self.post=relay
  if self.role=='collector':
   self.lib=l=c.CDLL(str(C/'simtest/ipc.so'))
   for fn in (l.fake_g,l.fake_r):fn.restype=c.c_void_p
   self.gz_node,self.ros_node=l.fake_g(self.part.encode()),l.fake_r()
   from bindings import check,LINK
   target=C/'simtest/ipc.so'
   assert any(row.split()[-1]==str(target) and int(row.split()[4])==target.stat().st_ino
              for row in Path('/proc/self/maps').read_text().splitlines() if str(target) in row)
   check(target,json.loads(LINK.read_bytes())['files'][str(target)])
   l.scan.argtypes=[c.c_char_p,c.c_size_t]*2
   l.scan.restype=l.tick.restype=None
  if post:self.post([1,2,0,0,[0.]*12+[1.,0.,0.,0.]])
 def attach(self,io,relay,epoch):
  io._connect(relay,epoch,self.lib)
 def info(self):
  r=self.role
  uid=dict(server='sv',bridge='br',collector='co')[r]
  rows=[]
  for ch,t,typ in [('scan','/b2/scan','gz.msgs.LaserScan'),('clock','/clock','gz.msgs.Clock')]:
   if r=='collector' and ch=='clock':continue
   rows.append(['P' if r=='server' else 'S',t,uid,r+ch,typ,'ipc-'+r])
   if r=='bridge':rows.append(['R','/'+ch,'/','dp17_bridge',('31' if ch=='scan' else '42')*16])
  self.count+=1
  if r=='bridge':
   if self.case=='identity':rows[0][2]='co'
   if self.case=='change' and self.count>6:rows[0][3]='other'
   if self.case=='gid':rows[1][-1]='ab'*16
   if self.case=='domain':self.domain+=1
   if self.case=='clock':rows[-1][-1]='31'*16
   if self.case=='disconnect':os._exit(81)
  if self.case=='scene' and r=='server':return [uid,self.part,None,rows,[],[1,2]]
  if self.case=='partition' and r=='server':self.part+='x'
  if r=='collector':
   return [uid,self.part,self.domain,rows,[['/scan','/','dp17_collector','sensor_msgs/msg/LaserScan','53'*16],
           ['/clock','/','dp17_collector','rosgraph_msgs/msg/Clock','64'*16]]]
  return [uid,self.part,None if r=='server' else self.domain,rows]+([list(WORLD),[1,2]] if r=='server' else [])
 def pump(self):
  if self.n>=1200:return
  if self.role=='collector' and self.case=='callback':block()
  for i in range(10):
   self.n+=1
   if self.role=='server':self.post([1,2,self.n,self.n*10*MS,[0.]*12+[1.,0.,0.,0.]])
   if self.role=='collector':
    self.lib.tick(self.n)
    if self.n>=100 and self.n%10==0:
     i=self.n//10-10
     a,b=[(m.assets.REF/'fixture/SYNTHETIC'/f'{i}.{s}').read_bytes() for s in 'GR']
     self.lib.scan(a,len(a),b,len(b))
 def close(self):
  if self.case=='native' and self.role=='collector':time.sleep(8)
  self.graph.members[self.role][:]=bytes(256)
  slot=self.graph.slots[self.role]
  if self.case=='retained' and self.role=='bridge':
   pid,rows,scene=json.loads(slot[:])
   slot[:]=dump([pid,[rows[0]],scene]).ljust(2048)
  else:slot[:]=bytes(2048)

class Trial(Integration):
 kind='SYNTHETIC'
 def __init__(self,case):self.case=case
 def passive(self,spec):
  self.graph=Graph(spec,self.case)
  return self.graph
 def create(self,role,spec):
  b=Boundary(role,spec[4],spec[3],self.case)
  b.graph=self.graph
  return b
 def process(self,role,spec,channels,link,err):
  if role=='collector':
   # Tiến trình thử chỉ sống một phiên. Trì hoãn quét chu kỳ trên 55.000 dòng tia.
   import gc
   gc.disable()
   if self.case in ('hang','detached','exit81','exit82','ipc','early','stage','missing'):
    link.recv(spec[5]+35*SEC)
    if self.case=='hang':block()
    if self.case=='detached':
     if not os.fork():
      os.setsid()
      import receipts
      receipts.emit(self.records,receipts.describe('descendant',spec[0]))
      block()
     time.sleep(.06)
     os._exit(83)
    if self.case.startswith('exit'):os._exit(int(self.case[-2:]))
    if self.case=='ipc':link.recv(spec[5]+35*SEC)
    if self.case=='early':link.send('receipt',{})
    if self.case=='stage':link.send('stage',3)
    if self.case=='missing':link.send('done',role)
    return
   if self.case=='writer':
    def broken(*args,**kwargs):raise OSError('writer/io')
    m.Window.receive=broken
   if self.case=='fsync':os.fsync=lambda fd:block()
   if self.case=='native':
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    signal.signal(signal.SIGTERM,signal.SIG_IGN)
  super().process(role,spec,channels,link,err)
  if role=='collector' and self.case=='exit_reap':
   link.sock.close()
   block()
 def native(self,host):
  class Synthetic(m.Native):
   kind='SYNTHETIC'
   def bind(self,cap,epoch):self.host.activate(self,cap,epoch)
  return Synthetic(host)
 def manager(self,host,root):
  base=host.emit
  def emit(k,v):
   if k=='receipt':
    if self.case=='ambiguous':
     base(k,v)
     raise OSError('receipt/uncertain')
    if self.case=='duplicate':base(k,v)
    if self.case=='failafter':
     base(k,v)
     base('failure','late/failure')
     return True
    if self.case=='late':time.sleep(4)
    if self.case=='tamper':
     with (root/'raw.ndjson').open('ab') as f:f.write(b'x')
    if self.case=='broken':host.link.sock.close()
   return base(k,v)
  host.emit=emit
  return super().manager(host,root)
 def verify(self,*args):
  if self.case=='ack':block()
  return super().verify(*args)

def negative(control):
 trace=[]
 p=Port(True,trace)
 p.subreaper()
 def refused(pid,pin):
  try:p.send(pid,pin,signal.SIGINT,now()+SEC)
  except ValueError as e:trace.append([now(),'refused',pid,str(e)])
  else:raise AssertionError('signal')
 refused(control,(0,0))
 a,b=pair()
 pid=os.fork()
 if not pid:
  a.close()
  Channel(b,'id',0).send('hello',None)
  select.select([b],[],[],1)
  os._exit(0)
 b.close()
 try:Channel(a,'id',control).recv(now()+SEC)
 except ValueError as e:assert str(e)=='credentials'
 else:raise AssertionError('credentials')
 rows=p.census()
 birth,fd=p.seen[pid]
 refused(pid,(birth+1,fd))
 a.close()
 assert select.select([fd],[],[],1)[0]
 refused(pid,(birth,fd))
 p.exit_reap(rows)
 refused(pid,(birth,fd))
 assert p.exits=={pid:0} and not p.census()
 p.owner.close()
 return trace

def suite(folder,control):
 cases={'ok':None,'identity':'owner/transport','scene':'scene','partition':'identity/domain',
  'clock':'gid/collision','gid':'endpoint','change':'identity change','domain':'identity/domain',
  'disconnect':'exit/81','early':'receipt/ambiguous','stage':'stage','missing':'missing',
  'ambiguous':'receipt/uncertain','duplicate':'receipt/ambiguous','failafter':'late/failure',
  'broken':'Bad file descriptor','tamper':'readback/raw.ndjson','exit81':'exit/81','exit82':'exit/82',
  'detached':'unexpected descendant'}
 cases.update(dict.fromkeys(['ipc','callback','hang','ack','late','native','fsync','exit_reap'],'timeout'))
 folder.mkdir()
 (folder/'control.json').write_bytes(dump(negative(control)))
 failed=[]
 for name,err in cases.items():
  limit=4*SEC if err=='timeout' else 8*SEC
  assert float(os.environ['DEADLINE'])-time.monotonic()>650
  res=supervise(Trial(name),limit)
  (folder/(name+'.json')).write_bytes(dump(res))
  trace=res['trace']
  signals=[e for e in trace if e[1]=='DISPATCHED']
  assert res['residue']=={} and not Path('/proc/self/task',str(os.getpid()),'children').read_text().strip()
  assert all(e[2]!=control and e[2] in res['exits'] for e in signals)
  ok=res['ACK']==(err is None) and (not err or any(err in e for e in res['errors']))
  if name in ('ambiguous','failafter','identity','change','broken'):ok &= err in res['first']
  if name=='ambiguous':
   ok &= any(len(e)>=4 and (e[2]=='receipt' or e[2:4]==['unconfirmed','receipt']) for e in trace)
  if name in ('hang','detached','ack','callback','native','fsync','exit_reap'):
   ok &= any(e[-1]==9 and res['exits'].get(e[2])==-9 for e in signals)
  if name=='ok':ok &= not signals and not res['errors'] and len(res['exits'])==5
  ok &= res['end']<res['hard']
  print(name,'PASS' if ok else 'FAIL',res['first'],res['errors'],round((res['end']-res['start'])/SEC,3),res['exits'],flush=True)
  if not ok:failed.append(name)
  if name!='ok':
   sys.path.insert(0,str(C/'checkpoint'))
   from pack import compact
   compact(m.storage.session(res['session']))
 assert not failed,failed

if __name__=='__main__':
 folder=Path(sys.argv[1])
 # Tiến trình đối chứng là anh em của supervisor, chỉ dừng bằng EOF.
 a,b=os.pipe()
 control=os.fork()
 if not control:
  os.close(b)
  active=select.select([a],[],[],150)[0]
  os._exit(0 if active and os.read(a,1)==b'' else 1)
 os.close(a)
 worker=os.fork()
 if not worker:
  os.close(b)
  suite(folder,control)
  os._exit(0)
 status=os.waitpid(worker,0)
 assert os.waitpid(control,os.WNOHANG)==(0,0)
 os.close(b)
 assert os.waitpid(control,0)==(control,0)
 print('Đối chứng',control,'còn sống tới EOF, reap 0',status,flush=True)
 assert status==(worker,0)
