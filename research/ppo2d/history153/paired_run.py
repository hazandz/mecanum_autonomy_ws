"""Vòng PPO dùng chung Session.collect, GAE và optimizer đã kiểm ở R3."""
import sys
sys.path[:0]=['.','candidate']
from dynamic import *
from history153 import Matched, Learning, Scoring, SCHEMA, valid
from learning import valid as tensor_check, pack
model=Matched
def density(policy,o,z,v,lp):
    for x,s in zip((o,z,v,lp),((1,policy.width),(1,3),(1,1),(1,))):tensor_check(x,s)
    v2,l2,_=policy.evaluate_actions(o,z)
    assert T.equal(v,v2) and T.equal(lp,l2)
    d=policy.get_distribution(o).distribution
    mu,sig=d.mean,d.stddev
    tensor_check(mu,(1,3));tensor_check(sig,(1,3))
    assert (sig>0).all()
    manual=(-(z-mu)**2/(2*sig**2)-sig.log()-math.log(math.sqrt(2*math.pi))).sum(1)
    assert T.equal(manual,lp)
    err=abs(float(lp.item())-sum(-.5*((a-b)/s)**2-math.log(s)-.5*math.log(2*math.pi) for a,b,s in zip(*[x[0].tolist() for x in (z,mu,sig)])))
    assert err<=2e-5
    return dict(obs=pack(o)[0],z=pack(z)[0],v=pack(v)[0][0],lp=pack(lp)[0],mu=pack(mu)[0],sigma=pack(sig)[0],err64=err)

def sample(p,o,deterministic):
 with T.no_grad():
  x=T.from_numpy(o[None].copy())
  return density(p,x,*p(x,deterministic=deterministic))

def value(p,o):
 valid(o,p.width)
 with T.no_grad():return p.predict_values(T.from_numpy(o[None].copy())).item()

def snap(e):
 return dict(pair=e.pair.proof,state=asdict(e.state),actions=e.actions,scene=e.c,physics=F._sources[e][2],margin=e.margin,length=e.length,near=e.near,peak=e.peak)
def restore(p,cp,pin):
 f=atomic.read(cp,pin);z=json.loads(f['state.json'])
 assert z["config"]["schema"]==SCHEMA[p.width] and len(z["obs"])==p.width
 p.load_state_dict(l.safe(f['weights.pt'],None))
 p.optimizer.load_state_dict(l.safe(f['adam.pt'],None))
 assert digest(p.optimizer.state_dict())==z['opt'] and l.hashes(p)==z['model']
 assert all(v['step'].item()==z['adam'] for v in p.optimizer.state.values())
 assert np.array_equal(p.infer(np.array(z['obs'],'f')),z['mean'])
 return z
def session(n,step):
 d,cfg=setup(n);p=model(cfg);cases=get(d/'train.lock')
 seed=cfg['seed'];T.manual_seed(seed);random.seed(seed);np.random.seed(seed)
 z=None;epoch=1
 if step:
  cp=d/f'CP{step}';z=restore(p,cp,get(d/f'ref{step}.json')['pin'])
  assert z['config']==cfg and z['steps']==step and all(sha(d/k)==v for k,v in z['records'].items())
  epoch=z['env']['state']['epoch']
 s=object.__new__(l.Session);s.p=p;s.e=e=Learning(cases[epoch-1:],cfg["width"],n);e.opt=SimpleNamespace(**cfg,**{}) ;e.opt.mode='dense'
 s.vec=DummyVecEnv([lambda:e])
 def checked(p,o,det):
  e.before(o)
  return sample(p,o,det)
 s.sample,s.value,s.apply=checked,value,l.apply
 s.steps=s.rounds=s.epochs=s.adam=0;s.current=None
 s.records={};s.cnt=collections.Counter()
 if z:
  e._epoch=epoch-1;o=s.vec.reset()[0]
  # Chỉ phục dựng trạng thái bằng lịch sử đã xác minh, không lấy mẫu hay cập nhật.
  for a in z['env']['actions']:
   o,_,t,b,_=e.step(np.array(a,'f'));assert not(t or b)
  assert serial(snap(e))==serial(z['env']) and np.array_equal(o,z['obs'])
  s.rng=z["rng"];s.current=o;s.steps=e.n=step;s.adam=z['adam'];s.epochs=z['epochs'];s.rounds=step//256
  s.records=z['records'];s.cnt.update(z['episodes']);l.set_rng(z['rng'])
 def before():
  assert e.n==s.steps+256;guard('tick')
 def check(k):assert k==256 and e.n==s.steps==s.rounds*256
 s.preupdate=before;s.check_length=check
 return s
def block(n,s,count):
 d,cfg=setup(n);p=s.p;e=s.e
 if s.current is not None:
  l.set_rng(s.rng);F.sweep=e.sweep;F.rays=lambda pos,b:core.scan(e.c,e.endtick,pos)
  e.before(s.current)
 start=time.monotonic();cpu=time.process_time();old=s.steps
 for _ in range(count):
  guard('train')
  j=s.rounds;lock(d/f'{j}.start',[s.steps,sha(d/'config.json'),time.time()])
  signal.alarm(600);rows,u=s.collect(256);signal.alarm(0)
  for r in rows:
   assert r['receipt']['schema']==r['following']['schema']==cfg['schema']
   assert r['receipt']['current']==r['following']['previous']
   assert r['receipt']['observation']==h(np.array(r['obs'],'f').tobytes())
   assert r['following']['observation']==h(np.array(r['next'],'f').tobytes())
   assert np.array_equal(r['next'][78:81],np.array(limiter.norm(r['limiter']),'f'))
   if r['reason']:s.cnt[r['reason']]+=1
  f=d/f'{j}.zlib';put(f,zlib.compress(serial([rows,u]),3));s.records[f.name]=sha(f)
  print(n,s.steps,s.adam,s.cnt,round(max(a['kl'] for a in u['updates']),6))
 x=guard('lưu');s.rng=l.rng()
 z=dict(config=cfg,model=l.hashes(p),opt=digest(p.optimizer.state_dict()),rng=s.rng,mean=p.infer(s.current).tolist(),obs=s.current.tolist(),env=snap(e),episodes=s.cnt,steps=s.steps,adam=s.adam,epochs=s.epochs,records=s.records,lineage=396272+s.steps)
 cp=d/f'CP{s.steps}';pin=atomic.publish(cp,{'weights.pt':run35.raw(p.state_dict()),'adam.pt':run35.raw(p.optimizer.state_dict()),'state.json':serial(z)})
 assert serial(restore(copy.deepcopy(p),cp,pin))==serial(z)
 lock(d/f'ref{s.steps}.json',dict(pin=pin,path=str(cp),weights=sha(cp/'weights.pt'),lineage=z['lineage']))
 wall=time.monotonic()-start
 log('progress.csv',dict(candidate=n,seed=cfg['seed'],lineage=z['lineage'],parent='tailFK396272',status='COMPLETE_CP',steps=s.steps,delta=s.steps-old,hz=round((s.steps-old)/wall,2),adam=s.adam,episodes=sum(s.cnt.values()),wall=round(wall,3),cpu=round(time.process_time()-cpu,3),rss_peak=x['rss'],mem=x['mem'],free=x['disk'],pin=pin))
 return s
def probe(e,p,o):
 s=e.state;e._check();assert s.hold.attributed() and s.done and not s.contact
 origin=s.p[:2];pos=s.p;est=s.estimate;last=s.issued_tick;q=s.limiter
 v=s.instantaneous;vmax=math.hypot(*v[:2]);wmax=abs(v[2]);dmax=s.distance;drift=0.;trace=[];clear=e.margin
 for tick in range(s.tick,s.tick+300,10):
  e.pair.check(o);a=p.infer(o);target=limiter.decode(a);rows=[]
  for t in range(tick,tick+10):
   if t%2==0:q=limiter.update(q,target,(t-last)*10000000);last=t
   v=limiter.velocity(q);dt,hit,g=core.travel(e.c,t,pos,v);clear=min(clear,g)
   rows.append([pos,v,q,dt,hit])
   if hit:return dict(stop=False,post_hit=True,post_clear=0,post=len(trace)+1),trace+[[tick,o.tolist(),a.tolist(),rows]]
   assert dt==.01
   vx,vy,w=v;vmax=max(vmax,math.hypot(vx,vy));wmax=max(wmax,abs(w))
   def far(point):
    x,y=ph.local(pos,point)
    times=[0.,*ph.extrema(-w*(x*vx+y*vy),vx*vx+vy*vy-w*(y*vx-x*vy),w,dt),dt]
    return max(math.dist(ph.advance(pos,v,u)[:2],point) for u in times)
   dmax=max(dmax,far(e.goal));drift=max(drift,far(origin))
   pos=ph.advance(pos,v,dt);meas=ph.encoder(v,dt)[1];est=ph.advance(est,meas,.01)
  trace.append([tick,o.tolist(),a.tolist(),rows])
  def tag(t,x,src):return sensor.Sample(s.epoch,t,t*10000000,x,src)
  packet=tag(t+1,core.scan(e.c,t+1,pos),sensor.SRC)
  o,_=sensor.assemble(s.epoch,t+1,e.goal,packet,tag(t+1,(est,meas),'FK'),tag(last,limiter.norm(q),'Q23'))
  o=e.record(o,packet,t+1)
 return dict(stop=vmax<=.01 and wmax<=.02 and drift<=.01 and dmax<=.05,vmax=vmax,wmax=wmax,drift=drift,dmax=dmax,post_clear=clear,post_hit=False,post=len(trace)),trace
def episode(c,p):
 e=Scoring([c],getattr(p,"width",81),p.scope);o,_=e.reset();ticks=[];obs=[];overshoot=False;loss=0;entry=None;first=None
 while True:
  assert e.n<1200 and o.dtype==np.float32 and o.shape==(e.width,) and np.isfinite(o).all() and (abs(o)<=1).all() and min(o[:73])>=0
  e.before(o);a=p.infer(o);obs.append((o.tolist(),a.tolist()))
  o,r,t,b,i=e.step(a);s=e.state
  for (pos,v,ns,hit,active),(k,last,q,dt,_,_,end) in zip(e.events,e.last_ticks):
   if not active:continue
   ticks.append((k,pos,v,q,last,dt,hit,ns,True,False))
   if ns>=1e9 and first is None:first=(k+1)*.01
   if math.dist(end[:2],e.goal)<=.05 and entry is None:entry=(k+1)*.01
   if end[0]>e.goal[0]:overshoot=True
   if len(ticks)>1 and ns==0 and ticks[-2][7]>0:loss+=1
  if t or b:break
 ok=i['T5'];assert ok==(i['reason']=='goal')==s.hold.attributed()
 ext={};tail=[]
 if ok and e.n+30<=1200:ext,tail=probe(e,p,o)
 sec=s.contact[0] if s.contact else s.tick*.01
 clear=min(ext.get('post_clear',10),e.margin);stop=ext.get('stop',False)
 hit=bool(s.contact or ext.get('post_hit'))
 v=np.array([r[2] for r in ticks]);acc=np.diff(v,axis=0)/.01;jerk=np.diff(acc,axis=0)/.01
 osc=int(((v[1:]*v[:-1]<0)&(abs(v[1:]-v[:-1])>.001)).sum())
 cross=next((k*.01 for k,pos,*_ in ticks if pos[0]>=c['plane']),None)
 passed=bool(c['motion'] and cross and s.p[0]>=c['plane']+.4 and ok and not hit and clear>=.1)
 wait=False
 if passed:
  vs=np.linalg.norm(v[:int(cross*100),:2],axis=1)
  wait=bool(cross>c['motion'][1]+.5 and any(max(vs[k:k+30])<=.04 and max(vs[:k])>=.07 for k in range(30,len(vs)-29,10)))
 feasible=shortest(c)
 m=dict(seed=c['seed'],kind=c['kind'],noise=c['noise'],valid=True,reason=i['reason'],steps=e.n,post=len(tail),t5=ok,stop=stop,collision=hit,full=bool(ok and stop and clear>=.10 and not hit),clear=clear,pre_clear=e.margin,post_clear=ext.get('post_clear'),error=s.distance,path=e.length,feasible=feasible,ratio=e.length/feasible if feasible else None,sec=sec,t5_s=first if ok else None,entry=entry,speed=e.length/sec,drift=ext.get('drift'),post_max_error=ext.get('dmax'),post_v=ext.get('vmax'),post_w=ext.get('wmax'),overshoot=overshoot,lost=loss,acc_rms=float(np.sqrt((acc[:,:2]**2).sum(1).mean())),jerk_rms=float(np.sqrt((jerk[:,:2]**2).sum(1).mean())),osc=osc,cross=cross,safe_pass=passed,wait_pattern=wait)
 return m,[obs,ticks,tail,e.receipts]
def evaluate(split,models):
 assert sha(split+'.lock')==get('criteria.lock')['panels'][split]
 cases=get(split+'.lock');assert len(cases)<=48
 if split=='holdout':assert models==get('freeze.lock')['models']
 for name in models:
  if name=='tailFK':p=reader;pin=ref['pin']
  else:
   n,k=name.split('@');d,cfg=setup(n);p=model(cfg)
   pin=get(d/f'ref{k}.json')['pin'];z=restore(p,d/f'CP{k}',pin);assert z['config']==cfg
   p.eval()
  if split=='holdout':assert pin==get('freeze.lock')['pins'][name]
  out=P('out')/(split+'-'+name);out.mkdir()
  lock(out/'start',[pin,sha(split+'.lock'),sha('paired_run.py'),time.time()])
  for j,c in enumerate(cases):
   x=guard('eval');start=time.monotonic();cpu=time.process_time()
   lock(out/f'{j}.start',[pin,h(serial(c)),time.time()])
   signal.alarm(600)
   p.scope=split+'-'+name
   m,tr=measure(c,p)
   signal.alarm(0)
   f=out/f'{j}.zlib';put(f,zlib.compress(serial(tr),3))
   row=dict(panel=split,candidate=name,id=j,pin=pin,**m,trace=sha(f),wall=time.monotonic()-start,cpu=time.process_time()-cpu)
   lock(out/f'{j}.json',row);log('paired_eval.csv',row)
   print(split,name,j,m['reason'],m['stop'],round(m['clear'],3),round(m['path'],3),m['t5_s'])
  guard('đóng EVAL')
def measure(c,p):
 # Chỉ tác động phép đo và tích phân ước lượng. Mẫu 0 là reset gốc.
 if 'offset_ns' not in c:return episode(c,p)
 base=ph.encoder;assert F.encoder is base
 k=-1
 def channel(v,dt):
  nonlocal k
  k+=1
  inc,w=base(v,dt)
  if not k:return inc,w
  t=c['offset_ns']+10000000*k
  i=bisect.bisect_right(rx,t)-1
  assert 0<=i and t<=rx[-1]
  return inc,(*w[:2],w[2]+g[i])
 try:
  F.encoder=ph.encoder=channel
  m,t=episode(c,p)
  assert k==10*m['steps']+sum(len(a[-1]) for a in t[2]) or m['collision']
  m['noise']=1
  return m,t
 finally:F.encoder=ph.encoder=base
