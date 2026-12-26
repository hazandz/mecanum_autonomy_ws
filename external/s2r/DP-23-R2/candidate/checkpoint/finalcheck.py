"""Đọc lại hồ sơ đã đóng sau thu hồi, đối chiếu nguồn gốc không nhập ứng viên."""
from pathlib import Path as P
import hashlib,json,sys
c=P(__file__).resolve().parents[1]
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
def audit(s):
 stats={}
 for state in sorted((s/'state').iterdir()):
  ctx=read(state)
  root=s/'sessions'/ctx['session']
  alt=root/'closure-failure.json'
  f=alt if alt.exists() else root/'closure.json'
  d=read(f)
  assert d['context']==ctx and d['files']['consume']==h(state)
  for k,v in d['files'].items():
   if k!='consume':assert h(root/k)==v,k
  tr=d['terminal']
  assert tr[-1][1:]==['residue',{}] and tr[0][1]=='pin'
  _,_,pid,par,uid,birth,fd=tr[0]
  assert any(e[1:3]==['reap',pid] for e in tr)
  status=d['status']
  if d['verified']:
   r,=d['records']
   assert [r[k] for k in ('pid','parent','uid','birth','role','session','exe')]==[pid,par,uid,birth,'terminal',ctx['session'],ctx['executable']]
   assert len(r['argv'])==len(r['env'])==64 and fd>=0
   assert tr[1][1:]==['exit',pid,0] and tr[2][1:]==['reap',pid,0] and ctx['start']<=r['at']<=tr[1][0]<=tr[-1][0]<=d['finished']
  final=root/'final.json'
  if status=='RECORDED':
   assert d['verified'] and not alt.exists() and final.exists()
   a=read(final)
   assert a['closure']==h(f) and a['session']==ctx['session'] and a['packet']==ctx['packet']
   assert d['finished']==a['finished']<=a['readback']<a['deadline']==d['deadline']<=ctx['end']
   assert a['accepted']==d['result']['accepted']==(not read(root/'ACK.json')['errors'])
   status+='_'+str(a['accepted'])
  else:assert not final.exists() and d['cleanup']=='CLEANUP_UNKNOWN'
  stats[status]=stats.get(status,0)+1
  print(root.name,pid,status,h(f))
 print('Tổng',stats)
 for name in ('ok','race','timeout','writer'):
  x,=[x for x in read(s/'whole'/(name+'.trace'))['results'] if x.get('ack')]
  root=s/'sessions'/x['session']
  d=read(root/'closure.json')
  assert x['closure']==h(root/'closure.json') and x['final']==h(root/'final.json')
  assert x['terminal']==d['terminal'] and x['finished']==d['finished']<=x['confirmed']<d['deadline']
 for name in ('no_supervisor','bad_supervisor'):
  q=read(s/'p02'/(name+'.json'))
  r=s/'sessions'/q['session']
  assert read(r/'closure.json')['files']['incomplete.json']==h(r/'incomplete.json')
  assert read(r/'incomplete.json')['evidence']['writer'] is None
if __name__=='__main__':
 for arg in sys.argv[1:]:audit(P(arg))
