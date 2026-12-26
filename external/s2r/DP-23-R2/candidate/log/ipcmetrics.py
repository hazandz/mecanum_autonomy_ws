from pathlib import Path as P
from hashlib import sha256
import shutil,json
def read(p):return json.loads(p.read_bytes())
f=P('process-final')
out=P('ipc-evidence')
out.mkdir()
counts=[0,0,0,0]
for p in sorted(f.glob('*.json')):
 if p.stem=='control':continue
 v=read(p)
 assert not v['residue'] and v['end']<v['hard'] and v['ACK']==(p.stem=='ok')
 assert v['trace'][-1][1:]==['ACK',v['ACK']]
 rows={}
 seen=set()
 signals=[]
 for e in v['trace']:
  if e[1]=='census':rows=e[2]
  if e[1]=='DISPATCHED':
   pid,birth,fd,sig=e[2:]
   assert rows[str(pid)][2:]==[birth,fd,pid] and sig in (2,15,9)
   signals.append(e)
  if e[1]=='exit':
   assert v['exits'][str(e[2])]==e[3]
  if e[1]=='reap':
   assert e[3] and e[2] not in seen
   seen.add(e[2])
 assert seen==set(map(int,v['exits']))
 counts[0]+=1
 counts[1]+=len(seen)
 counts[2]+=len(signals)
 counts[3]+=sum(e[-1]==9 for e in signals)
 print(p.stem,v['first'],v['ACK'],len(seen),len(signals),v['hard']-v['end'])
 if p.stem=='ok':
  sid=v['session']
  root=P('../sessions')/sid/'writer'
  assert root.resolve()==P.cwd().parent/'sessions'/sid/'writer' and root.stat().st_mode&0o777==0o700
  shutil.copytree(root,out/'ok')
  for k,h in v['receipt']['files'].items():
   assert sha256((root/k).read_bytes()).hexdigest()==h==sha256((out/'ok'/k).read_bytes()).hexdigest()
  b=read(root/'events.json')['binding']
  assert b['session']==sid and b['domain']==v['domain'] and b['partition']==v['partition']
  assert all(v['owners'][r]==b['processes'][uid][0] for r,uid in b['owners'].items())
  assert len(b['transport'])==5 and len(b['ros'])==2
  print(root,b)
print('Số ca, reap, gửi, SIGKILL',counts)
assert counts[0]==28
