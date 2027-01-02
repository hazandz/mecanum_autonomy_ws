"""Phân tích vết sẵn có. Không nạp policy để chấm lại."""
import sys
sys.path[:0] = ['.', 'candidate']
from dynamic import *
from exposure import save, data
from verify2 import obs_check
from verify_next import check_trace, check_train
from audit2 import audit


def pairwise(q):
    for name, mix in q.items():
        if not name.startswith('MIX@'):
            continue
        fix = name.replace('MIX','FIX')
        for label in ['all','dynamic','static']:
            a,b = [[r for r in rows if label=='all' or (r['feasible'] is None)==(label=='dynamic')]
                   for rows in (q[fix],mix)]
            yield dict(candidate=name,baseline=fix,stratum=label,n=len(a),**compare(a,b))


def verify(split):
    q = summary(split)
    cases = get(split+'.lock')
    if split=='holdout':
        assert set(q)==set(get('freeze.lock')['models'])
    for name,rows in q.items():
        d = P('out')/(split+'-'+name)
        assert len(cases)==len(rows)==len(list(d.glob('*.start')))
        pin, panel_hash, _, stamp = get(d/'start')
        assert panel_hash==sha(split+'.lock')
        if split=='holdout':
            assert get('freeze.lock')['time']<stamp and get('freeze.lock')['pins'][name]==pin
        else:
            assert stamp>get('ready.lock')['time']
        totals = collections.Counter()
        for i,(r,c) in enumerate(zip(rows,cases)):
            guard('tick')
            path = d/f'{i}.zlib'
            assert r['id']==i and r['seed']==c['seed'] and r['trace']==sha(path)
            assert get(d/f'{i}.start')[:2]==[r['pin'],h(serial(c))] and r['pin']==pin
            trc = data(path)
            ticks,post = check_trace(r,c,trc)
            obs = obs_check(c,trc)
            assert r['full']==(r['t5'] and r['stop'] and not r['collision'] and r['clear']>=.1)
            totals.update(dict(ticks=ticks,post=post,obs=obs))
            if r['full']:
                continue
            last = trc[1][-1]
            m = c['motion']
            # Một hộp chuyển động ngược chiều có thể chiếm đúng vị trí hiện tại.
            # Chỉ đối chiếu hình học tại tick đã lưu, không đưa biến này vào actor.
            alias = {}
            if c['kind'].startswith('cross'):
                for k,p,*_ in reversed(trc[1][::10]):
                    t = k/100
                    other = 2*t-m[1]
                    if not (.55<=other<=1.8 or 2.6<=other<=5.5):
                        continue
                    x,_,s,v,stop,y = m
                    alt = dict(c,motion=[x,other,-s,v,stop,y])
                    if max(abs(a-b) for a,b in zip(core.moving(c,t),core.moving(alt,t)))>1e-12:
                        continue
                    if core.scan(c,k,tuple(p))==core.scan(alt,k,tuple(p)):
                        alias = dict(t=t,other=other,delta_y_500ms=abs(core.moving(c,t+.5)[2]-core.moving(alt,t+.5)[2]))
                        break
            detail = dict(panel=split,candidate=name,id=i,seed=c['seed'],kind=c['kind'],
                tc=m[1] if m else '',sign=m[2] if m else '',speed=m[3] if m else '',
                reason=r['reason'] if not r['t5'] else ('hold' if not r['stop'] else 'clear'),
                sec=r['sec'],cross=r['cross'],clear=r['clear'],error=r['error'],last_tick=last[0],
                position=last[1],velocity=last[2],last_action=trc[0][-1][1],contact=last[6],
                hold_ns_max=max(x[7] for x in trc[1]),post=post,alias=alias,
                trace=str(path),sha256=r['trace'])
            log('events.csv',detail)
        stat = gate(*[[r for r in group if r['feasible'] is not None] for group in (q['tailFK'],rows)])
        log('retention.csv',dict(panel=split,candidate=name,static_ok=stat['retain'],**totals,**gate(q['tailFK'],rows)))
        print(split,name,totals)


def checkpoints():
    check_train()
    audit(P('.'),'actual.csv')
    vectors = get('tailFK.vectors.json')['vectors']
    x = T.tensor([a['obs'] for a in vectors])
    with T.no_grad():
        for f in sorted(P('out').glob('*/ref*.json')):
            d = f.parent
            cfg = setup(d.name)[1]
            p = warm(cfg)
            old = p.compute(x)[0]
            link = get(f)
            assert sha(P(link['path'])/'weights.pt')==link['weights']
            z = restore(p,P(link['path']),link['pin'])
            new = p.compute(x)[0]
            assert T.equal(old.stddev,new.stddev)
            kl = T.distributions.kl.kl_divergence(old,new).sum(1)
            log('drift.csv',dict(name=d.name,steps=z['steps'],adam=z['adam'],lineage=z['lineage'],
                 kl_mean=kl.mean().item(),kl_max=kl.max().item(),mu_max=abs(old.mean-new.mean).max().item(),
                 weights=link['weights'],pin=link['pin']))


if __name__=='__main__':
    checkpoints()
    save('control_pairs.csv',list(pairwise(summary('dev'))))
    for split in ['dev','holdout']:
        verify(split)
    guard('đóng kiểm tra')
