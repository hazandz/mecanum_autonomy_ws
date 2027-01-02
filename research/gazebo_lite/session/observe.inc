from collections import Counter,defaultdict
from gz.msgs10.laserscan_pb2 import LaserScan as NativeScan
def native(m):
 emit('native',stamp(m),rx=time.monotonic_ns(),wire=m.SerializeToString().hex())
assert gz.subscribe(NativeScan,'/scan',native)
def trigger(m):
 emit('render_trigger',stamp(m),rx=time.monotonic_ns())
assert gz.subscribe(NativeScan,'/b23/render_trigger',trigger)
receipts=defaultdict(list)
def touch(m):
 rx=time.monotonic_ns()
 with lock:
  t=stamp(m)
  emit('packet',t,epoch=epoch,rx=rx,clock_at_rx=clock[-1] if clock else None,n=len(m.contact),wire=m.SerializeToString().hex())
  for j,a in enumerate(m.contact):
   pair=[a.collision1.name,a.collision2.name]
   ids=(a.collision1.id,a.collision2.id)
   contacts.setdefault(t,[]).append(pair)
   rec=time.monotonic_ns()
   receipts[t].append((epoch,stamp(a),ids,rx,j,rec))
   emit('touch',t,pair=pair,ids=ids,time=stamp(a),rx=rx,epoch=epoch,record=rec,index=j)
# Chỉ dùng thông tin đếm và ID cặp của ECM để kiểm đủ callback trong phép đo.
stream=None
states=defaultdict(dict);pairs=defaultdict(list)
def complete(t):
 global stream
 if stream is None:stream=open(Path.home()/'ecm.tsv')
 while len(states[t])<5 or sum(states[t].values())>len(pairs[t]):
  off=stream.tell();s=stream.readline()
  if not s.endswith('\n'):stream.seek(off);return False
  if not s.startswith('post\t'):continue
  phase,it,ns0,m,k,i,*z=s.split('\t')
  a=int(ns0)
  if k=='state':
   assert int(i) not in states[a]
   states[a][int(i)]=int(z[0])
  if k=='pair':pairs[a].append((int(z[0]),int(z[1])))
 with lock:
  assert len(receipts[t])<=len(pairs[t])
  if len(receipts[t])<len(pairs[t]):return False
  assert Counter(pairs[t])==Counter(x[2] for x in receipts[t])
  assert all(x[:2]==(epoch,t) for x in receipts[t])
  return True
def consume(t):
 with lock:
  read=time.monotonic_ns()
  assert complete(t)
  for e,st,ids,rx,j,rec in receipts[t]:
   assert rec<=read and rx<=rec
   emit('consumed',t,ids=ids,index=j,epoch=e,stamp=st,rx=rx,record=rec,read=read,accept=time.monotonic_ns(),at=clock[-1])
