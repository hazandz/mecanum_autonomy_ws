import sys
sys.path[:0]=['.','candidate']
from evaluate import *
from verify_next import check_trace
import datetime
R=P.cwd().parents[1]/'PPO-NEXTGEN'/'8c656a62089d1b6cb4a9ac1ae320c4a2'
def parity():
 p=model(config(0,'CONTROL'));p.eval()
 assert not p.optimizer.state
 print('Adam',len(p.optimizer.state),'critic',l.hashes(p)==prev['model'],p.parent.log_std.tolist())
 for j,k in enumerate(['near','cross-','static']):
  c=gen.scene(632781000+j,k,0,1)
  traces=[]
  for i,m in enumerate([reader,p]):
   lock('out/par%d%d.start'%(j,i),[c,time.time()])
   signal.alarm(600);res,tr=episode(c,m);signal.alarm(0)
   check_trace(res,c,tr)
   traces.append(serial([res,tr]))
  assert traces[0]==traces[1]
  put('out/par%d.zlib'%j,zlib.compress(traces[0]))
  print('Trùng',k,res['reason'],res['steps'],res['post'],h(traces[0]))
def audit(root,file):
 rows=list(csv.DictReader(open(root/'progress.csv')))
 for n in dict.fromkeys(row['candidate'] for row in rows):
  guard('kiểm')
  d=root/'out'/n;cfg=get(d/'config.json');rr=[x for x in rows if x['candidate']==n]
  for r in rr:
   step=int(r['steps']);cp=d/f'CP{step}'
   f=atomic.read(cp,r['pin']);z=json.loads(f['state.json'])
   assert z['steps']==step and z['adam']==int(r['adam']) and z['config']==cfg and z['lineage']==396272+step
   assert all(sha(d/k)==v for k,v in z['records'].items())
  wall=sum(float(r['wall']) for r in rr);cpu=sum(float(r['cpu']) for r in rr)
  cnt=collections.Counter();updates=[];adv=[];rews=[];sat=0;diff=0;err=0;near=[];masks=0
  for j in range(step//256):
   assert get(d/f'{j}.start')[:2]==[256*j,sha(d/'config.json')]
   batch,u=json.loads(zlib.decompress((d/f'{j}.zlib').read_bytes()));assert len(batch)==256
   updates.extend(u['updates']);tail=0
   for a in reversed(batch):
    if a['reason']:cnt[a['reason']]+=1
    mask=int(not(a['term'] or a['trunc']));assert a['mask']==mask
    masks+=1-mask
    tail=a['reward']+.995*(not a['term'])*a['vn']-a['v']+.995*cfg['gae']*mask*tail
    err=max(err,abs(tail-a['adv']))
    adv.append(a['adv']);rews.append(a['reward'])
    assert all(min(1,max(-1,x))==y for x,y in zip(a['z'],a['box']))
    sat+=int(a['z']!=a['box'])
    diff+=int(any(abs(x-y)>1e-5 for x,y in zip(a['box'],a['next'][78:])))
    if a['obs'][72]<.005:near.append(math.hypot(*a['velocity'][:2]))
  assert cnt==z['episodes'] and sum(v['applied'] for v in updates)==z['adam'] and err<.0001
  stamp=lambda s:datetime.datetime.fromtimestamp(s,datetime.timezone.utc).isoformat()
  end=stamp((cp/'COMPLETE').stat().st_mtime)
  item=dict(name=n,steps=step,adam=z['adam'],episodes=masks,goal=cnt['goal'],collision=cnt['collision'],stuck=cnt['stuck'],cp=len(rr),wall=wall,cpu=cpu,hz=step/wall,start=stamp(get(d/'0.start')[2]),complete_mtime=end,allocated=sum(x.stat().st_blocks*512 for x in [d,*d.rglob('*')]),extra_start=len(list(d.glob('*.start')))-step//256,kl_max=max(v['kl'] for v in updates),clip=np.mean([v['clip'] for v in updates]),adv_std=np.std(adv),gae_err=err,reward_mean=np.mean(rews),rmin=min(rews),rmax=max(rews),saturated=sat,issued_diff=diff,near_v=np.mean(near) if near else '',lineage=z['lineage'],pin=r['pin'])
  log(file,item);print(n,step,wall,item['hz'],item['kl_max'],sat,diff,err)
if __name__=='__main__':
 if 'old' in sys.argv:parity();audit(R,'historical.csv')
 else:audit(P('.'),'actual.csv')
