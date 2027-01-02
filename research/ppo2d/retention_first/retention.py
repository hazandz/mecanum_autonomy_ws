"""PPO-NEXTGEN-02, chỉ nghiên cứu Python2D. Dùng cùng runner R1 đã kiểm băm."""
import sys,bisect
sys.path[:0]=['.','candidate']
import evaluate as ev,training as tr
from audit2 import R
from evaluate import *
from compare_next import summary,compare,stats
gyro=P.home()/'codex-artifacts/PPO/TAILFK-EMPIRICAL-20270101-01/gyro.json'
assert sha(gyro)=='b45491eb1a61fe027a4c31db75cf32a51005457b5186c4e3fef99c900a118c69'
rx,g=get(gyro)
def measured(c,p):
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
ev.episode=measured
def panel2(offset,n):
 cases=[]
 for j in range(n):
  for kind in 'near open static wide cross+ cross- block open static cross- cross+ near'.split():
   seed=offset+len(cases);c=gen.scene(seed,kind,0,1)
   if len(cases)%12>=7:c['offset_ns']=random.Random(seed+76100213).randrange(1,300000000)
   cases.append(c)
 return cases
def mk(i,track):
 seq='wide open static near static open wide open'.split()
 return [gen.scene(641000000+1000*i+j,seq[j%8]) for j in range(64)]
gen.mk=mk
def params(i,n):
 cfg=config(i,n)
 factor={'LOW':16,'WALL':16,'MICRO':64}[n]
 cfg.update(seed=32701100+i,wall=.0015/factor,radial=0 if n=='WALL' else .00055/factor,extension=sha('retention.py'))
 return cfg
tr.config=params
def init():
 lock('dev.lock',panel2(681030000,1));lock('holdout.lock',panel2(691030000,2))
 lock('criteria.lock',dict(DEV_ONLY=True,one_use=True,limit=1200,panels={k:sha(k+'.lock') for k in ['dev','holdout']},T5=[.05,.03,.05,1],post=[.05,.01,.01,.02,3],clear=.1,gyro=sha(gyro),runner=sha('retention.py'),eval=sha('evaluate.py'),compare=sha('compare_next.py'),base=ref['pin'],primary='Trung vị ΔT5 cùng đạt, giảm ít nhất 0,10 s và CI95 trên <0, không tăng trung vị đường >5 mm, không va mới. Đường và nhóm chỉ thăm dò.',gate='Không mất cặp T5/giữ/đủ, không va mới, p10 hở giảm tối đa 5 mm, trung vị hở giảm tối đa 2 mm, jerk bình quân tăng tối đa 2%. Không giảm số đủ nhóm động/nhiễu. Chọn DEV theo đủ, thời gian, đường, tên. Không kết luận tương đương từ mẫu nhỏ.',plan='LOW và WALL 512. Tiếp tục tốt nhất đủ cổng đến 1536 nếu có tín hiệu thời gian hoặc tăng đủ. Nếu cả hai trượt, MICRO 512. Chỉ 1 lần holdout sau khóa.',bootstrap=270102))
 prepare(['LOW','WALL','MICRO'],11)
 allcases=[gen.scene(632781000+j,k,0,1) for j,k in enumerate(['near','cross-','static'])]
 for root2 in (R,P('.')):
  for f in [*root2.glob('out/*/train.lock'),root2/'dev.lock',root2/'holdout.lock']:allcases+=get(f)
 assert len(allcases)==len({c['seed'] for c in allcases})==len({serial([c['start'],c['goal'],c['blocks'],c['motion']]) for c in allcases})
 lock('distinct.lock',dict(n=len(allcases),digest=h(serial(allcases))))
 # Kiểm riêng mask terminal, horizon và cutoff với giá trị giải tích
 for term,trunc,expected in [(True,False,1),(False,True,2.99),(False,False,2.99)]:
  r=dict(v=0.,vn=2.,reward=1.,term=term,trunc=trunc)
  l.gae([r]);assert abs(r['adv']-expected)<1e-6
 print('Tách cảnh',len(allcases))
def gate(a,b):
 d=compare(a,b)
 slope=np.array([r['clear'] for r in b])-np.array([r['clear'] for r in a])
 below=np.percentile([r['clear'] for r in b],10)-np.percentile([r['clear'] for r in a],10)
 jerk=np.mean([r['jerk_rms'] for r in b])/np.mean([r['jerk_rms'] for r in a])
 ok=not any(d[k] for k in ['t5_10','stop_10','full_10','collision_01']) and below>=-.005 and np.median(slope)>=-.002 and jerk<=1.02
 return dict(retain=bool(ok),p10_delta=float(below),clear_med=float(np.median(slope)),jerk_ratio=float(jerk),full=sum(x['full'] for x in b),dt=d['t5_s_median'],ds=d['path_median'])
def rank():
 q=summary('dev');a=q.pop('tailFK')
 scores={n:gate(a,b) for n,b in q.items()}
 print(scores)
 return sorted([n for n,d in scores.items() if d['retain']],key=lambda n:(-scores[n]['full'],scores[n]['dt'],scores[n]['ds'],n)),scores
def run():
 init()
 evaluate('dev',['tailFK'])
 train(['LOW','WALL'],0,2,1)
 evaluate('dev',['LOW@512','WALL@512'])
def choose():
 order,scores=rank()
 assert order
 best=order[0];n,k=best.split('@')
 pins={'tailFK':ref['pin'],best:get(P('out')/n/f'ref{k}.json')['pin']}
 lock('freeze.lock',dict(models=list(pins),pins=pins,scores=scores,criteria=sha('criteria.lock'),time=time.time()))
 evaluate('holdout',list(pins))
if __name__=='__main__':
 if sys.argv[1]=='run':run()
 else:
  assert get('criteria.lock')['runner']==sha('retention.py')
  if sys.argv[1]=='micro':train(['MICRO'],0,2,1);evaluate('dev',['MICRO@512']);rank()
  if sys.argv[1]=='extend':
   n=rank()[0][0].split('@')[0]
   s=session(n,512);s.rng=l.rng()
   assert serial(s.rng)==serial(get(P('out')/n/'CP512/state.json')['rng'])
   block(n,s,4);evaluate('dev',[n+'@1536']);rank()
  if sys.argv[1]=='select':choose()
