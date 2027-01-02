"""Đếm từ rollout thực đã chốt và kiểm cặp cùng thứ tự minibatch."""
import csv
import json
import zlib
from collections import defaultdict, Counter
from pathlib import Path as P


def read(path):
    return json.loads(P(path).read_bytes())


def data(path):
    return json.loads(zlib.decompress(P(path).read_bytes()))


def save(path,rows):
    with open(path,'x') as f:
        writer = csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def exposure(end):
    episodes, groups, phases, curve = [], [], [], []
    orders = {}
    configs = [read(f'out/{n}/config.json') for n in ('MIX','FIX')]
    assert {k for k in configs[0] if configs[0][k]!=configs[1][k]} == {'name','train','track'}
    for a,b in zip(read('out/MIX/train.lock'),read('out/FIX/train.lock'),strict=True):
        assert all(a[k]==b[k] for k in ('seed','start','goal','bias'))
        if a['motion']:
            assert b['motion'] is None and b['kind']=='static'
        else:
            assert a==b
    for n in ['MIX','FIX']:
        d = P('out')/n
        cases = read(d/'train.lock')
        slots = defaultdict(Counter)
        for j in range(end//256):
            rows,u = data(d/f'{j}.zlib')
            order = [v['indices'] for v in u['updates']]
            assert order==orders.setdefault(j,order)
            for r in rows:
                slot = slots[r['epoch']]
                slot['steps'] += 1
                slot['ticks'] += len(r['ticks'])
                if r['reason']:
                    slot[r['reason']] += 1
                    slot['ended'] += 1
                m = cases[r['epoch']-1]['motion']
                if m:
                    for k in range((slot['steps']-1)*10,(slot['steps']-1)*10+len(r['ticks'])):
                        slot['within'] += abs(k/100-m[1])<=.5
                        slot['after'] += k/100>=m[1]
            if (j+1)%4==0:
                curve.append(dict(name=n,steps=(j+1)*256,started=len(slots),
                                  **{k:sum(s[k] for s in slots.values()) for k in ('ended','goal','collision','stuck','horizon')},
                                  dynamic_steps=sum(s['steps'] for e,s in slots.items() if cases[e-1]['motion'])))
        assert sum(s['steps'] for s in slots.values())==end
        for e,s in slots.items():
            c = cases[e-1]
            m = c['motion']
            phase = 'static'
            if m:
                phase = 'early' if m[1]<2 else ('middle' if m[1]<4.05 else 'late')
            episodes.append(dict(name=n,epoch=e,seed=c['seed'],kind=c['kind'],phase=phase,
                tc=m[1] if m else '',sign=m[2] if m else '',speed=m[3] if m else '',
                **{k:s[k] for k in ('steps','ticks','within','after','ended','goal','collision','stuck','horizon')}))
    for fields,table in [(('name','kind'),groups),(('name','kind','phase','sign'),phases)]:
        bins = defaultdict(list)
        for row in episodes:
            bins[tuple(row[k] for k in fields)].append(row)
        for key,rr in bins.items():
            table.append(dict(zip(fields,key),started=len(rr),reached_tc=sum(r['after']>0 for r in rr),
                         min_speed=min(r['speed'] for r in rr),max_speed=max(r['speed'] for r in rr),
                         **{k:sum(r[k] for r in rr) for k in ('steps','ticks','within','after','ended','goal','collision','stuck','horizon')}))
    return dict(exposure=groups,phases=phases,realized=episodes,curve=curve)


if __name__=='__main__':
    import sys
    end = int(sys.argv[1])
    for name,table in exposure(end).items():
        if 'save' in sys.argv:
            save(name+'.csv',table)
        if name=='exposure':
            for r in table:
                print(*(r[k] for k in ('name','kind','started','steps','ended','goal','collision','stuck','reached_tc')))
