"""Thống kê chỉ từ log đã ghi. Không gọi mô hình hay môi trường."""
import os, json, math, time, signal
from pathlib import Path
from decimal import Decimal,localcontext
from collections import Counter
F=Path(os.environ['TMPDIR']).parent
def guard():
    b=time.clock_gettime(time.CLOCK_BOOTTIME)-44312
    m=time.monotonic()-41620.24
    assert abs(b-m)<1 and max(b,m)<2000
    return int(2000-max(b,m))
signal.alarm(guard())
def slow(v):
    with localcontext(prec=160):
        return sum(Decimal(str(x))**2 for x in v[:2])<=Decimal('.0009') and abs(v[2])<=.05
def angle(o):return math.atan2(o[73],o[74])
def calc(rows,mode,start,end):
    guard()
    r=[x for x in rows if mode=='all' or mode=='zone' and 'xa' not in x['bad0'] or mode=='mask' and x['mask'] or mode=='common' and start<=x['i']<=end]
    ts=[t for x in (rows if mode=='zone' else r) for t in x['ticks'] if mode!='zone' or 'xa' not in t['bad']]
    pairs=[(x,y) for x,y in zip(r,r[1:]) if y['i']==x['i']+1]
    res=dict(dec=len(r),ticks=len(ts),pairs=len(pairs),tick_slow=sum(slow(t['issued']) for t in ts))
    for k in ('target_before','target','issued'):
        res[k+'_slow']=sum(slow(x[k]) for x in r)
        res[k+'_rev']=[sum(x[k][i]*y[k][i]<0 for x,y in pairs) for i in range(3)]
    for k in ('obs','actor_obs'):
        res[k+'_rad']=math.fsum(abs(math.remainder(angle(y[k])-angle(x[k]),2*math.pi)) for x,y in pairs)
    return res
def combine(seq):
    return {k:([sum(v) for v in zip(*(r[k] for r in seq))] if isinstance(a,list) else sum(r[k] for r in seq)) for k,a in seq[0].items()}
def clock(x):return (x['i']-1)*10
cases=['E%02d'%i for i in range(16)]
groups={(c,a):[] for c in cases for a in 'ABC'}
with (F/'steps.jsonl').open() as stream:
    for line in stream:
        guard()
        x=json.loads(line)
        groups[x['case'],x['arm']].append(x)
modes=['all','zone','mask','common']
out={}
for c in cases:
    start=next(x['i'] for x in groups[c,'A'] if x['mask'])
    end=min(len(groups[c,a]) for a in 'ABC')
    assert start<=end
    for a in 'ABC':
        rows=groups[c,a]
        last=rows[-1]
        ts=[t for x in rows for t in x['ticks']]
        inside=False
        ins=[];outs=[]
        for t in ts:
            if inside!=('xa' not in t['bad']):
                inside=not inside
                (ins if inside else outs).append(t['t'])
        assert len(ins)==last['entries']
        masks=[clock(x) for x in rows if x['mask']]
        eff=[clock(x) for x in rows if x['effective']]
        out[a+c]=dict(case=c,arm=a,length=len(rows),terminal=last['info']['reason'] or 'censored',path=last['path'],
            enter=ins,exit=outs,longest=last['longest'],mask0=masks[0] if masks else None,effective0=eff[0] if eff else None,
            common=[start,end],**{k:calc(rows,k,start,end) for k in modes})
totals={}
for a in 'ABC':
    v=[out[a+c] for c in cases]
    totals[a]=dict(terminal=Counter(r['terminal'] for r in v),enter=sum(len(r['enter']) for r in v),exit=sum(len(r['exit']) for r in v),
        entered=sum(bool(r['enter']) for r in v),path=math.fsum(r['path'] for r in v),longest=max(r['longest'] for r in v),
        wins=sum(r['terminal']=='goal' and out['A'+r['case']]['terminal']!='goal' for r in v),
        losses=sum(r['terminal']!='goal' and out['A'+r['case']]['terminal']=='goal' for r in v),
        **{k:combine([r[k] for r in v]) for k in modes})
data=json.dumps(dict(cases=out,totals=totals),ensure_ascii=False,allow_nan=False).encode()
path=F/'metrics.json'
assert path.resolve()==path and not path.is_symlink()
guard()
with path.open('xb',buffering=0) as f:
    guard()
    assert f.write(data)==len(data)
