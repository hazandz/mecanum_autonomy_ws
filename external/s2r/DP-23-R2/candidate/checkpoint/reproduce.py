"""Phát lại bằng chứng gốc, không chạy mã cũ, không tiêu thụ lại phiên."""
from pathlib import Path as P
import os,json,hashlib
base=P(os.environ['B'])/'candidate'
def read(p):return json.loads(p.read_bytes())
s=base/'evidence'
case=read(s/'whole/timeout.trace')
ctx=read(s/'state'/case['key'])
root=s/'sessions'/ctx['session']
ack=read(root/'ACK.json')
assert hashlib.sha256((root/'ACK.json').read_bytes()).hexdigest()==(root/'ACK.sha256').read_text()
v=read(root/'supervisor.json')['result']
t=v['start']
assert v['hard']==t+4000000000 and ack['recorded']-v['hard']==20203516
assert not (root/'readback.json').exists() and not (s/'whole/timeout-reuse.trace').exists()
print('T0',t,'hard',v['hard'],'reserve',v['reserve'],'end',v['end']-t)
for name,trace in [('supervisor',v['trace']),('transaction',ack['outer']),('watchdog',case['results'][0]['trace'])]:
 for e in trace:
  if e[1] in ('deadline','recovery','DISPATCHED','exit','reap','residue'):print(name,e[0]-t,e[1:])
print('ACK',ack['recorded']-t,'muộn',ack['recorded']-v['hard'])
for name in ('relay','relay_reverse'):
 v=read(s/'reg/ab'/('B_'+name+'.json'))
 assert v['relay']==v['expected'][0] and 'kind' in v['actual'][0] and v['actual']!=v['expected']
 print(name,v['expected'],v['actual'],v['secondary'])
