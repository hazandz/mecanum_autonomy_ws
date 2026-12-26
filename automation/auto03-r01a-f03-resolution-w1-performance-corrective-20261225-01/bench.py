"""Đo hàng đợi bằng bản ghi đã lưu. Không khởi tạo context."""
import copy,importlib.util,json,sys,time,threading,hashlib,collections,csv,math
from pathlib import Path as P
from mecanum_nav_rl.runtime_simulation import b23_runner as new
J=P.cwd()
R=J.parent/'auto03-r01a-r06c-duplicate-corrective-f03-stop-20261223-01'
F=P(new.__file__).relative_to(J)
C=J.parent/'auto03-r01a-critical-path-recovery-20261225-01'
W=P(json.load(open(C/'PINS.json'))['Rebound']).parent
pins=json.load(open(J/'pins.json'))['pins']
h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert h(R/F)==pins[str(R/F)] and h(J/F)=='4ebe1bb805b4e718cfaa341b58294e8bd2a59ae5cec6e27ffb7abfb1b508a6cb'
spec=importlib.util.spec_from_file_location(new.__package__+'.control_w1',R/F)
old=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=old
spec.loader.exec_module(old)
source=W/'worker-events.jsonl'
assert h(source)==pins[str(source)]
ev=[json.loads(x) for x in open(source)]
rows=list(csv.DictReader(open(C/'W1.csv')))
period=10_000_000
clock=time.monotonic_ns
cpu=time.thread_time_ns
def stats(a):
 s=sorted(a)
 return [len(a),sum(a),*[s[math.ceil(len(s)*q)-1] for q in (.50,.95,.99,1)]]
def digest(a):
 return hashlib.sha256(json.dumps(a,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
groups=[]
for x in ev[469:1113]:
 if x['event']=='PHYSICS_PAIR':
  assert x['facts']['iteration']==int(rows[len(groups)]['iteration'])
  groups.append([])
 groups[-1].append((x['event'],x['facts']))
assert len(groups)==46
window=sum(groups,[])
assert len(window)==644
pairs=[g[0] for g in groups]
for event,f in window:
 z=new._w1_snapshot(event,f)
 assert z==f and z is not f and digest(z)==digest(f)
def micro(name,data):
 times=[[],[]]
 for i in range(22):
  for k in ([0,1] if i%2==0 else [1,0]):
   t=cpu()
   for e,f in data:
    if k:new._w1_snapshot(e,f)
    else:copy.deepcopy(f)
   if i>=2:times[k].append(cpu()-t)
 return [name,len(data),times,[stats(x) for x in times]]
def wait_until(t):
 dt=t-clock()
 if dt>0:time.sleep(dt/1e9)
def run(module,burst):
 n=138
 received=[]
 ages=[]
 stamps=[]
 def write(e,f,*,collected_ns):
  now=clock()
  ages.append(now-collected_ns)
  stamps.append(collected_ns)
  received.append((e,f))
 class Sink:
  record=staticmethod(write)
  def close(self):pass
 q=module.QueuedRunEvidence(Sink())
 q.begin_producer_timing()
 ticks=[]
 begin=clock()+20_000_000
 def ticker():
  for i in range(n//2):
   wait_until(begin+i*2*period)
   ticks.append(clock())
 th=threading.Thread(target=ticker)
 th.start()
 depths=[]
 cost=[]
 wall=[]
 lag=[]
 for i,g in enumerate(groups*3):
  due=begin+(i//burst)*burst*period
  wait_until(due)
  start=clock()
  c=cpu()
  for e,f in g:q.record(e,f)
  cost.append(cpu()-c)
  wall.append(clock()-start)
  lag.append(clock()-due)
  depths.append(q._queue.qsize())
 trace=q.end_producer_timing()
 q.close(deadline_ns=clock()+2_000_000_000)
 th.join(2)
 assert not th.is_alive() and len(ticks)==69
 assert stamps==sorted(stamps) and received==window*3 and digest(received)==digest(window*3)
 assert q._queue.unfinished_tasks==0 and not q._thread.is_alive() and min(ages)>=0
 return dict(source=h(P(module.__file__)),burst=burst,checksum=digest(received),records=len(received),
     traced=len(trace['records']),omitted=trace['omitted'],depth=stats(depths),final=q._queue.qsize(),
     age=stats(ages),cpu=stats(cost),wall=stats(wall),due=stats(lag),tick=stats([y-x for x,y in zip(ticks,ticks[1:])]),
     tick_late=stats([v-begin-i*2*period for i,v in enumerate(ticks)]),depths=depths,ages=ages,producer_cpu=cost,
     producer_wall=wall,lag=lag,ticks=ticks)
out=dict(start=clock(),input=h(source),rows=digest(window),eligible=sum(k in new._W1_EVENTS for k,f in window),
 micro=[micro('pair',pairs*10),micro('window',window)],runs=[])
for burst in (1,10):
 for m in (old,new,new,old):
  result=run(m,burst)
  out['runs'].append(result)
  print(m.__name__,burst,result['cpu'],result['depth'],result['age'],result['tick'],flush=True)
print([x[-1] for x in out['micro']])
with open('logs/bench/result.json','x') as log:json.dump(out,log)
