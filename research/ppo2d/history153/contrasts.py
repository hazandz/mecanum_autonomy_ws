"""Thống kê theo cặp cảnh. Chỉ đọc vết, không lấy mẫu action hoặc chuyển trạng thái."""
import sys
sys.path[:0] = ['.', 'candidate']
from experiment import *
from exposure import data

groups = ['all','dynamic','static+near','cross+','cross-','approach','block',
          'near','static','wide','open','gyro','nominal','early','middle','late']


def member(group,c):
    m = c['motion']
    return group in ['all', c['kind'], 'dynamic' if m else 'static+near',
                     'gyro' if 'offset_ns' in c else 'nominal',
                     ('early' if m[1]<2 else 'middle' if m[1]<4.05 else 'late') if m else '']


def ci(values,median=False):
    if not values:
        return ('','','')
    rng = np.random.default_rng(270103)
    fn = np.median if median else np.mean
    low,high = np.percentile(fn(rng.choice(values,(5000,len(values))),axis=1),[2.5,97.5])
    return float(fn(values)),float(low),float(high)


def label(r):
    if r['collision']:
        return 'collision'
    if not r['t5']:
        return r['reason']
    return 'hold' if not r['stop'] else 'clear' if not r['full'] else 'full'


def report(split):
    q = summary(split)
    cases = get(split+'.lock')
    for name,rows in q.items():
        for c,r in zip(cases,rows,strict=True):
            assert r['seed']==c['seed']
            r['entry50']=r['entry'] is not None
            r['stuck']=r['reason']=='stuck'
            r['timeout']=r['reason']=='horizon'
    for name,rows in q.items():
        for group in groups:
            sample=[r for r,c in zip(rows,cases) if member(group,c)]
            if not sample:
                continue
            row=stats(sample)
            row.update(entry50=sum(r['entry50'] for r in sample),p10=float(np.percentile([r['clear'] for r in sample],10)))
            log('metrics.csv',dict(split=split,model=name,group=group,**row))
        if name=='tailFK':
            continue
        refs=['tailFK']
        if name.startswith('H'):
            refs.append('C'+name[1:])
        for base in refs:
            for group in groups:
                paired=[(a,b) for a,b,c in zip(q[base],rows,cases) if member(group,c)]
                if not paired:
                    continue
                a,b=map(list,zip(*paired))
                refrow=dict(split=split,model=name,base=base,group=group,n=len(paired))
                pairs=compare(a,b)
                for key in ('full','collision','t5','stop','entry50','stuck','timeout','overshoot',
                            'lost','clear','error','jerk_rms','acc_rms','sec','speed','osc','t5_s','path',
                            'drift','post_max_error','post_v','post_w'):
                    values=[y[key]-x[key] for x,y in paired if x[key] is not None and y[key] is not None
                            and (key!='path' or (x['t5'] and y['t5']))]
                    med=key in ('path','t5_s','clear')
                    effect,lo,hi=ci(values,med)
                    log('paired_effects.csv',dict(**refrow,metric=key,pairs=len(values),median=med,
                        delta=effect,lo=lo,hi=hi,n01=pairs.get(key+'_01',''),n10=pairs.get(key+'_10',''),
                        p=pairs.get(key+'_McNemar','')))
                if group in ('all','static+near','dynamic'):
                    log('retained.csv',dict(**refrow,**gate(a,b)))
        if name.startswith('H'):
            diagnostic(split,name,rows,q,cases)


def diagnostic(split,name,rows,q,cases):
    n,k=name.split('@')
    d,cfg=setup(n)
    pin=get(d/f'ref{k}.json')['pin']
    state=l.safe(atomic.read(d/f'CP{k}',pin)['weights.pt'],None)
    w=state['history_policy_net'].numpy()
    for i,(c,r) in enumerate(zip(cases,rows)):
        guard('tick')
        f=P('out')/(split+'-'+name)/f'{i}.zlib'
        assert sha(f)==r['trace']
        obs,ticks,post,proofs=data(f)
        x=np.array([o for o,a in obs],'f')
        diff=x[:,81:]-x[:,:72]
        assert not diff[0].any()
        residual=diff@w.T
        mag=np.linalg.norm(residual,axis=1)
        m=c['motion']
        alias=distinct=0
        # Tạo hình học đối dấu chỉ để chẩn đoán tính phân biệt của phép đo.
        if c['kind'].startswith('cross'):
            for j in range(len(obs)-1,0,-1):
                tick=10*j
                t=tick/100
                other=2*t-m[1]
                if not (.55<=other<=1.8 or 2.6<=other<=5.5):
                    continue
                alt=dict(c,motion=[m[0],other,-m[2],*m[3:]])
                def measurement(k):
                    return np.asarray(sensor.classify(core.scan(alt,k,tuple(ticks[k][1])),k*10**7),'f')
                if np.array_equal(measurement(tick),x[j,:72]):
                    alias=1
                    if not np.array_equal(measurement(tick-10),x[j,81:]):
                        distinct=1
                        break
        a=q['C'+name[1:]][i]
        tail=q['tailFK'][i]
        log('diagnostic.csv',dict(split=split,name=name,id=i,seed=c['seed'],kind=c['kind'],
            control=label(a),history=label(r),tail=label(tail),rescued=int(a['collision'] and r['full']),
            lost=int(a['full'] and not r['full']),new_collision=int(not a['collision'] and r['collision']),
            tc=m[1] if m else '',sign=m[2] if m else '',speed=m[3] if m else '',alias=alias,distinct=distinct,
            steps=len(x),nonzero=int(np.count_nonzero(mag)),residual_rms=float(np.sqrt(np.mean(mag**2))),
            residual_max=float(mag.max()),last=residual[-1].tolist(),contact=ticks[-1][6],sec=r['sec'],
            hold_ns_max=max(v[7] for v in ticks),end_error=r['error'],post=len(post),trace=str(f),sha256=r['trace']))


if __name__=='__main__':
    verify()
    for split in ['dev','holdout']:
        report(split)
    guard('đóng thống kê')
