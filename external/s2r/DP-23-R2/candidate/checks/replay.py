import os,sys,uuid,signal,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import packet as p,storage as s
from contracts import dump,parse,sha
from supervisor import Port
from channel import now
after=sys.argv[1]!='before'
assert now()+350*10**9<int(os.environ['DEADLINE_NS'])
base=s.ZONE/sys.argv[1]
base.mkdir()
def swap():
 a=base/'safe'
 a.mkdir()
 s.save(a/'control',b'ok')
 rd,wr=os.pipe()
 rr,ww=os.pipe()
 pid=os.fork()
 if not pid:
  os.close(wr)
  assert os.read(rd,1)==b'x'
  a.rename(base/'was')
  a.mkdir()
  os.write(ww,b'x')
  os._exit(0)
 real=os.open
 def wrapped(path,*args,**kwargs):
  if path==a and not getattr(wrapped,'used',False):
   wrapped.used=True
   os.write(wr,b'x')
   assert os.read(rr,1)==b'x'
  return real(path,*args,**kwargs)
 os.open=wrapped
 try:s.save(a/'probe',b'test')
 except ValueError as e:print('B01',e)
 finally:os.open=real
 assert os.waitpid(pid,0)==(pid,0)
 assert (base/'was/control').read_bytes()==b'ok'
 assert not (base/'was/probe').exists()
 print('B01 đích thay thế có tệp', (a/'probe').exists())
 assert (a/'probe').exists()!=after
swap()
for case in ('ok','writer'):
 key=str(uuid.uuid4())
 path=s.ZONE/'packets'/(key+'.json')
 h=s.save(path,dump(p.schema(key,p.binding())))
 s.save(path.with_suffix('.sha256'),h.encode())
 v=p.run(key,h,21,str(s.ZONE/'sessions'),fault='' if case=='ok' else case)
 s.save(base/(case+'.json'),dump(v))
 print(case,v.get('accepted'),v.get('detail'))
 root=s.session(v['session'])
 ack=parse(s.load(root/'ACK.json'))
 r=parse(s.load(root/'supervisor.json'))['result']
 b=s.load(root/'writer/manager.json')
 manager=parse(b)
 print(key,root,r['exits'],r['errors'],ack['errors'],manager['errors'],ack['manager_sha256'],sha(b))
 print('B04', [e[1] for e in r['trace'][:12]])
 assert not r['residue'] and not Path('/proc/self/task',str(os.getpid()),'children').read_text().strip()
 assert v['accepted']==(case=='ok') and (ack['manager_sha256']==sha(b))==(after or case=='ok')
 assert (root/'readback.json').exists() and ack['first']==r['first']
 if case=='writer':
  assert r['first']=='writer/io' and 'accounting' in manager['errors'] and ack['exit']==83
  assert ('accounting' in ack['errors'])==after
  if after:
   assert ack['writer']==manager['receipt']
   assert len(ack['writer']['files'])==4
   for k,d in ack['writer']['files'].items():assert d==sha(s.load(root/'writer'/k))
   assert ack['evidence']['errors']==manager['errors']
 if after and case=='ok':assert manager['witness'][-1]['phase']=='removed/server'
trace=[]
port=Port(True,trace)
port.subreaper()
pid=os.fork()
if not pid:
 time.sleep(.2)
 os._exit(0)
port.census()
birth,fd=port.seen[pid]
try:port.send(pid,(birth+1,fd),signal.SIGINT,now()+10**9)
except ValueError:pass
else:raise AssertionError()
time.sleep(.25)
port.exit_reap(port.census())
assert not port.census() and port.exits=={pid:0}
port.owner.close()
print(trace)
assert any(x[1]=='attempt' for x in trace)==after
