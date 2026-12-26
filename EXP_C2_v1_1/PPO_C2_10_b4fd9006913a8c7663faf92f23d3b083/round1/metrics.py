import time,resource,os,hashlib,sys,shutil,json
from pathlib import Path
R,S,E,P,W,O=map(lambda k:Path(os.environ[k]),'RSE PWO'.replace(' ',''))
def elapsed():return max(time.clock_gettime(time.CLOCK_BOOTTIME)-62200,time.monotonic()-59508)
def guard(reserve=600):
    assert 0<elapsed()<2700-reserve and resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<2097152
    assert shutil.disk_usage(R).free>2**31
    for d in R,W,O:
        assert d.resolve()==d
def sha(p):
    assert p.resolve()==p and p.is_relative_to(R)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def put(p,data):
    guard()
    assert p.resolve()==p and (p.is_relative_to(W) or p.is_relative_to(O))
    with p.open('xb') as f:f.write(data.encode() if isinstance(data,str) else data)
def verify():
    for f,d,n in [(E/'manifest.sha256','31a23317e4d72c9b2433f5f0fd0832b9fbf4b3cb9b58ebfaebcc2ba43dfa7948',148),(E/'round1/lock.sha256','3a84be86c38453a321dfedbe583fe6795e27cdc7ea1cc77fe9395a51e190b026',51),(P/'manifest.sha256','4589873f0dc0cbc187d22fe9ca58d217baeb238dc1d18625ebd1cf45b63db982',288)]:
        assert sha(f)==d
        rows=f.read_text().splitlines()
        assert len(rows)==n
        for row in rows:
            guard(180)
            h,p=row.split('  ',1)
            assert sha(R/p)==h,p
        print(n,d,elapsed())
    assert sha(E/'round1/ppo.json')=='fec04a00d946287e8c5e74b26b39f6010d4885b1d0e8ba661885a2e4e2092649'
    assert sha(S/'C/round2/proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
    assert sha(P/'P1_2/ck50/model.zip')=='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
import statistics as st,math,itertools
from collections import Counter,defaultdict
def read(f):return json.loads(f.read_bytes())
def stream(f):
    with f.open() as data:
        for l in data:
            assert elapsed()<2050
            yield json.loads(l)
def compact(xs):
    return dict(n=len(xs),mean=st.fmean(xs) if xs else None,median=st.median(xs) if xs else None,max=max(xs,default=None))
def slow(v):return math.hypot(*v[:2])<=.03 and abs(v[2])<=.05
def phase(d,train):
    guards=Counter()
    terms=Counter()
    evidence=defaultdict(list)
    gain=0
    longest=0
    streak=0
    prev=None
    seq=0
    stepseq=0
    ga={}
    if train:
        for i in range(1,21):ga[i]=read(d/('gae%02d.json'%i))['data']
    for r in stream(d/('steps.jsonl' if train else 'eval_steps.jsonl')):
        tick=r['tick']
        if tick==10:
            prev=None
            streak=0
            stepseq=0
        guards['steps']+=1
        guards['cutoff']+=int(r['cutoff'])
        guards['+15']+=int(r['bonus'])
        guards['horizon']+=int(r['trunc'])
        zone=r['distance_start']<=.15
        full=r['hold']!=None and r['hold']<=tick-10
        lost=any(z['lost'] for z in r['events'])
        end=not r['bad']
        partial=end and not full
        streak=streak+1 if full else 0
        seq=max(seq,streak)
        longest=max(longest,r['longest'])
        guards['full']+=full
        guards['lost']+=lost
        guards['end']+=end
        guards['partial']+=partial
        guards['lost_recovered']+=lost and end
        guards['exit']+=sum('xa' in z['bad'] and 'xa' not in prior for prior,z in zip([prev['bad'] if prev else ([] if zone else ['xa'])]+[e['bad'] for e in r['events']],r['events']))
        guards['paid']+=r['b']>0
        guards['paid_outside_end']+=r['b']>0 and r['distance']>.15
        guards['paid_while_lost']+=r['b']>0 and lost
        guards['paid_without_full']+=r['b']>0 and not full
        if prev and partial_prev:guards['transient']+=not full
        partial_prev=partial
        if zone:
            guards['zone']+=1
            mean=[x*y for x,y in zip(r['mean'],[.25,.2,.8])]
            for name,v in [('mean',mean),('target',r['target']),('truth',r['v'])]:
                guards[name+'_slow']+=slow(v)
                evidence[name+'_xy'].append(math.hypot(*v[:2]))
                evidence[name+'_w'].append(abs(v[2]))
            evidence['zone_r0'].append(r['r0'])
            evidence['zone_b'].append(r['b'])
        if train:
            a=ga[r['cycle']][r['index']][1]
            for name,cond in [('full',full),('lost',lost),('partial',partial),('end',end),('in_fast',zone and not end)]:
                if cond:evidence['adv_'+name].append(a)
        gain+=r['b']
        terms.update(r['info']['parts'])
        prev=r
    return dict(count=guards,components=terms,b=gain,r0=math.fsum(terms.values()),max_ticks=longest,max_full_steps=seq,summary={k:compact(v) for k,v in evidence.items()})
def optimizer(d):
    rows=list(stream(d/'cycles.jsonl'))
    used=defaultdict(set)
    mb=Counter()
    epochids=defaultdict(set)
    logs=defaultdict(list)
    for u in stream(d/'minibatches.jsonl'):
        i=u['cycle']
        mb['attempt']+=1
        mb['blocked']+=u['blocked']
        if u['updated']:
            mb['adam']+=1
            used[i].update(u['ids'])
            epochids[i,u['epoch']].update(u['ids'])
        for k in ['kl','entropy','clip']:
            logs[k].append(u[k])
            if u['updated']:logs['real_'+k].append(u[k])
    n=sum(len(v) for v in used.values())
    cycles={i for (i,e),ids in epochids.items() if len(ids)==1024}
    assert n==sum(r['unique'] for r in rows) and mb['adam']==rows[-1]['adam']
    return dict(count=mb,cycles_full=len(cycles),epochs=sum(len(v)==1024 for v in epochids.values()),coverage=n,repeated=64*mb['adam']-n,passes=len(cycles)>=10 and n>=10240,std=[math.exp(v) for v in rows[-1]['log_std_out']],**{k:compact(v) for k,v in logs.items()})
def groups(data):
    out={}
    for k in ['H','J','E','N','all']:
        s=[r for r in data if k=='all' or r['case'][0]==k]
        g={x:sum(r[x] for r in s) for x in ['goal','entered','reentries','lost_count','length','stationary','early_brake','rotation','positive_non_goal','censored']}
        g.update(ends=Counter(r['end'] for r in s),far_stop=sum(r['stationary'] and not r['entered'] for r in s),
            positive_r0=sum(not r['goal'] and r.get('r0_sum',r['return_to_date'])>0 for r in s),max_ticks=round(max(r['longest_s'] for r in s)*100),
            fail_s=compact([r['seconds'] for r in s if not r['goal'] and not r['censored']]),
            stuck_s=compact([r['seconds'] for r in s if r['end']=='stuck']),cutoff_s=compact([r['seconds'] for r in s if r['censored']]))
        out[k]=g
    h,j,e,n=[out[k]['goal'] for k in 'HJEN']
    out['level']='M0' if h+j+e+n==0 else 'dưới M1' if h<6 else 'M1' if j<6 else 'M2' if min(e,n)<8 else 'M3'
    out['screen']=h>=6 and min(out[k]['entered'] for k in 'EN')>=14
    return out
def pair(a,b):
    out={}
    for k in ['H','J','E','N','all']:
        c=Counter()
        dt=[]
        for x,y in zip(a,b,strict=True):
            assert x['case']==y['case']
            if k!='all' and x['case'][0]!=k:continue
            key='win' if x['goal']<y['goal'] else 'loss' if x['goal']>y['goal'] else 'tie'
            c[key]+=1
            c['delta']+=y['goal']-x['goal']
            c['miss']+=x['entered'] and not y['entered']
            c['gain']+=y['entered'] and not x['entered']
            c['stuck_to_cut']+=x['end']=='stuck' and y['censored']
            if x['end']==y['end']=='stuck':
                dt.append(y['seconds']-x['seconds'])
                c['later']+=y['length']>x['length']
                c['earlier']+=y['length']<x['length']
        out[k]=dict(count=c,signal=c['delta']>={'H':3,'J':3,'N':4}[k] if k in 'HJN' else None,dt_stuck=compact(dt))
    return out
def compare(old,new,skip=(),limit=None):
    diffs=Counter()
    count=0
    for x,y in itertools.islice(itertools.zip_longest(old,new),limit):
        count+=1
        if x is None or y is None:diffs['length']+=1
        else:diffs.update(k for k in x if k not in skip and x[k]!=y.get(k))
    return dict(count=count,diff=diffs)
def main():
    H=E/'round1'
    a=O/'A'
    b=O/'B'
    old=H/'C-LR10'
    data={k:list(stream(O/k/'results.jsonl')) for k in 'AB'}
    ev=read(O/'eval.json')
    for arm in data:
        assert [r['case'] for r in data[arm]]==[x['id'] for x in ev]
        for r in stream(O/arm/'eval_steps.jsonl'):
            c=ev[r['attempt']-1]
            assert r['seed']==c['noise'] and r['case']==c['id'] and r['tick']==r['step']*10
    base=list(stream(H/'results.jsonl'))
    f=[r for r in stream(E.parent/'PPO-C2-06-e6cf6b868a59b38d94bf65e3b3eb7fe4/round1/results.jsonl') if r['arm']=='F']
    report={k:dict(train=phase(O/k,True),evaluation=phase(O/k,False),optimizer=optimizer(O/k),groups=groups(data[k]),versus_F=pair(f,data[k])) for k in 'AB'}
    report['B_vs_A']=pair(data['A'],data['B'])
    report['repro']=dict(initial=read(old/'initial.json')==read(a/'initial.json')==read(b/'initial.json'),
        steps=compare(stream(old/'steps.jsonl'),stream(a/'steps.jsonl'),['arm']),
        eval=compare(stream(H/'eval_steps.jsonl'),stream(a/'eval_steps.jsonl'),['arm']),
        cycles=compare(stream(old/'cycles.jsonl'),stream(a/'cycles.jsonl'),['arm','cpu','seconds','elapsed','clock','free','peak_kib']),
        batches=compare(stream(old/'minibatches.jsonl'),stream(a/'minibatches.jsonl')),
        cases=compare((r for r in base if r['arm']=='C-LR10'),data['A'],['arm']),
        gae=sum(sha(old/('gae%02d.json'%i))==sha(a/('gae%02d.json'%i)) for i in range(1,21)),
        actors=sum(read(old/('ck%02d/COMPLETE.json'%i))['actor']==read(a/('ck%02d/COMPLETE.json'%i))['actor'] for i in range(21)),
        first=compare(stream(a/'steps.jsonl'),stream(b/'steps.jsonl'),['arm','pre_bootstrap','b'],1024),
        first_batch=compare(stream(a/'minibatches.jsonl'),stream(b/'minibatches.jsonl'),['adv','normalized','loss'],1))
    put(O/'metrics.json',json.dumps(report,ensure_ascii=False,allow_nan=False))
if __name__=='__main__':main()
