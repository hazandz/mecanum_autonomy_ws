"""Kiểm dữ liệu đã lưu. Không tạo rollout hoặc đánh giá lại policy trên Env."""
import sys
sys.path[:0] = ['.', 'candidate']
from experiment import *
from audit2 import audit
from exposure import data
from verify2 import obs_check


def receipt(o, proof, prior, epoch, tick):
    x = np.asarray(o,'f')
    valid(x,len(o))
    c = proof['current']
    assert proof['schema']==SCHEMA[len(o)] and proof['observation']==h(x.tobytes())
    assert proof['repeat']==(tick==0)
    assert (c['source'],c['frame'],c['epoch'],c['generation'])==(sensor.SRC,'lidar_frame',epoch,1)
    assert c['ns']==tick*10000000 and c['sectors']==h(x[:72].tobytes())
    assert proof['previous']==(prior['current'] if tick else c)
    if len(o)==153:
        assert proof['previous']['sectors']==h(x[81:].tobytes())


def training4():
    audit(P('.'),'actual.csv')
    orders = {}
    for n in arms:
        d,cfg = setup(n)
        cases = get(d/'train.lock')
        other = setup(('H' if n[0]=='C' else 'C')+n[-1])[1]
        assert {k for k in cfg if cfg[k]!=other[k]}=={'schema','width','name'}
        steps = max(int(k.stem[3:]) for k in d.glob('ref*.json'))
        assert len(list(d.glob('*.start')))==steps//256
        slots = collections.defaultdict(collections.Counter)
        prior = last = None
        for j in range(steps//256):
            guard('tick')
            rows,u = data(d/f'{j}.zlib')
            order = [v['indices'] for v in u['updates']]
            assert order==orders.setdefault((cfg['seed'],j),order)
            for r in rows:
                ep,tick = r['epoch'],r['tick']-10
                c = cases[ep-1]
                m = c['motion']
                assert r['receipt']['current']['episode']==n+'/'+str(c['seed'])+c['kind']
                assert len(r['obs'])==len(r['next'])==cfg['width']
                if tick==0:
                    assert (last is None and ep==1) or (last['reason'] and last['epoch']+1==ep)
                    q,when = limiter.REST,0
                else:
                    assert last['next']==r['obs'] and last['following']==r['receipt']
                receipt(r['obs'],r['receipt'],prior,ep,tick)
                receipt(r['next'],r['following'],r['receipt'],ep,tick+10)
                assert r['term']==(r['reason'] not in (None,'horizon'))
                assert r['trunc']==(r['reason']=='horizon')
                assert r['terminal_observation']==(r['next'] if r['reason'] else None)
                assert (not r['term'] or r['vn']==0) and r['T5']==(r['reason']=='goal')
                assert math.isclose(r['reward'],sum(r['parts'].values()),rel_tol=1e-6,abs_tol=2e-5)
                target = limiter.decode(np.array(r['box'],'f'))
                row = slots[ep]
                row['steps']+=1
                for k,(_,v,Q,dt,hit,_) in enumerate(r['ticks'],tick):
                    if k and k%2==0:
                        q = limiter.update(q,target,(k-when)*10000000)
                        when = k
                    assert q==tuple(map(tuple,Q)) and limiter.velocity(q)==tuple(v)
                    row['ticks']+=1
                    if m:
                        row['after']+=k/100>=m[1]
                        row['within']+=abs(k/100-m[1])<=.5
                assert np.array_equal(np.array(limiter.norm(q),'f'),r['next'][78:81])
                if r['reason']:
                    row[r['reason']]+=1
                prior,last = r['receipt'],r
            if (j+1)%4==0:
                step=256*(j+1)
                link=get(d/f'ref{step}.json')
                model=Matched(cfg)
                z=restore(model,d/f'CP{step}',link['pin'])
                assert z['obs']==last['next'] or last['reason']
                assert z['config']==cfg and z['steps']==step
                hist=n.startswith('H')
                log('updates.csv',dict(name=n,steps=step,adam=z['adam'],pin=link['pin'],
                    weights=link['weights'],history_norm=model.history_policy_net.norm().item() if hist else 0,
                    value_norm=model.history_value.norm().item() if hist else 0,
                    started=len(slots),dynamic=sum(v['steps'] for e,v in slots.items() if cases[e-1]['motion'])))
        for ep,row in slots.items():
            c=cases[ep-1]
            m=c['motion']
            log('exposure.csv',dict(name=n,rng=cfg['seed'],epoch=ep,seed=c['seed'],kind=c['kind'],
                phase=('sớm' if m[1]<2 else 'giữa' if m[1]<4.05 else 'muộn') if m else 'tĩnh',
                tc=m[1] if m else '',sign=m[2] if m else '',speed=m[3] if m else '',
                **{k:row[k] for k in ('steps','ticks','within','after','goal','collision','stuck','horizon')}))
        print('Đã đối chiếu',n,steps,len(slots))


def evaluation4(split):
    cases=get(split+'.lock')
    groups=summary(split)
    if split=='holdout':
        assert set(groups)==set(get('freeze.lock')['models'])
    for name,rows in groups.items():
        guard('kiểm EVAL')
        d=P('out')/(split+'-'+name)
        pin,panel,code,stamp=get(d/'start')
        assert code==sha('paired_run.py') and panel==sha(split+'.lock')
        assert len(list(d.glob('*.start')))==len(cases)==len(rows)
        if split=='holdout':
            assert get('freeze.lock')['time']<stamp and get('freeze.lock')['pins'][name]==pin
        total=count=0
        for i,(r,c) in enumerate(zip(rows,cases,strict=True)):
            guard('tick')
            f=d/f'{i}.zlib'
            assert r['trace']==sha(f) and r['pin']==pin and r['seed']==c['seed']
            assert get(d/f'{i}.start')[:2]==[pin,h(serial(c))]
            obs,ticks,post,proofs=data(f)
            seq=[o for o,_ in obs]+[o for _,o,*_ in post]
            assert len(proofs)==len(seq)+int(not(post and post[-1][-1][-1][-1]))
            for j,o in enumerate(seq):
                assert len(o)==(153 if name.startswith('H') else 81)
                receipt(o,proofs[j],proofs[j-1],1,j*10)
            slim=[[[o[:81],u] for o,u in obs],ticks,[[t,o[:81],u,b] for t,o,u,b in post]]
            a,b=check_trace(r,c,slim)
            total+=a+b
            count+=obs_check(c,slim)
            assert r['full']==(r['t5'] and r['stop'] and not r['collision'] and r['clear']>=.10)
        print(split,name,'tick',total,'đo',count)


if __name__=='__main__':
    verify()
    if 'train' in sys.argv:
        training4()
    for split in ('dev','holdout'):
        if split in sys.argv:
            evaluation4(split)
    guard('đóng kiểm')
