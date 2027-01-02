"""Tách điều kiện duy trì và chênh theo cặp trên vết, không chạy môi trường."""
import sys
sys.path.insert(0,'.')
from exposure import read,save
from compare_next import summary,compare,np


def summarize():
    gates,individual = [],[]
    for split in ('dev','holdout'):
        q = summary(split)
        for name,rows in q.items():
            for a,b in zip(q['tailFK'],rows,strict=True):
                assert a['seed']==b['seed']
                delta = {k:b[k]-a[k] for k in ('full','t5','stop','collision','clear','jerk_rms','acc_rms')}
                if a['t5'] and b['t5']:
                    delta.update({k:b[k]-a[k] for k in ('path','t5_s')})
                else:
                    delta.update(path=None,t5_s=None)
                individual.append(dict(panel=split,candidate=name,id=a['id'],kind=a['kind'],
                                       seed=a['seed'],gyro=a['noise'],**delta))
            for label in ['all','dynamic','static_all','gyro','nominal']:
                def take(r):
                    return {'all':True,'dynamic':r['feasible'] is None,
                            'static_all':r['feasible'] is not None,'gyro':r['noise']==1,
                            'nominal':r['noise']==0}[label]
                x,y = [list(filter(take,t)) for t in (q['tailFK'],rows)]
                d = compare(x,y)
                med = float(np.median([b['clear']-a['clear'] for a,b in zip(x,y)]))
                p10 = [float(np.percentile([a['clear'] for a in t],10)) for t in (x,y)]
                jerk = [float(np.mean([a['jerk_rms'] for a in t])) for t in (x,y)]
                losses = sum(d[k] for k in ['full_10','t5_10','stop_10','collision_01'])
                retain = losses==0 and med>=-.002 and p10[1]-p10[0]>=-.005 and jerk[1]<=1.02*jerk[0]
                gates.append(dict(panel=split,candidate=name,group=label,n=len(x),
                    full=sum(b['full'] for b in y),hits=sum(b['collision'] for b in y),
                    t5=sum(b['t5'] for b in y),hold=sum(b['stop'] for b in y),
                    p10=p10[1],p10_delta=p10[1]-p10[0],med_delta=med,
                    jerk=jerk[1],ratio=jerk[1]/jerk[0],loss_flags=losses,retain=retain))
    save('gates.csv',gates)
    save('deltas.csv',individual)


if __name__=='__main__':
    summarize()
