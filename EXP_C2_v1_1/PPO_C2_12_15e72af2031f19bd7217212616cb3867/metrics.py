import time,resource,os,hashlib,sys,shutil,json
from pathlib import Path
R,S,E,P,W,O=map(lambda k:Path(os.environ[k]),'RSE PWO'.replace(' ',''))
def elapsed():return max(time.clock_gettime(time.CLOCK_BOOTTIME)-81219,time.monotonic()-78527)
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
    for f,d,n in [(E/'manifest.sha256','bb5741c85f86b73edbecdc1a2192ebfeb4938e32e73c7d4b96dcdfacd3da08a0',262),(E/'round1/lock.sha256','57d5f13d33e0afb8123c314b37e7e9b6d2750fa3ba8bda2fb0107b4e0e5693bd',53),(P/'manifest.sha256','4589873f0dc0cbc187d22fe9ca58d217baeb238dc1d18625ebd1cf45b63db982',288)]:
        assert sha(f)==d
        rows=f.read_text().splitlines()
        assert len(rows)==n
        for row in rows:
            guard(180)
            h,p=row.split('  ',1)
            assert sha(R/p)==h,p
        print(n,d,elapsed())
    assert sha(E/'round1/ppo.json')=='fec04a00d946287e8c5e74b26b39f6010d4885b1d0e8ba661885a2e4e2092649'
    assert sha(E/'round1/metrics.json')=='3244eade3f6e86233982537fc1cdbdef2a90c80fe77b7b8d344079378b62d0e9'
    assert sha(E/'round1/B/ck20/model.zip')=='72a21efd7966b694a35552a9121c5bed9cc711edbd9bec6b238eccdd98dda328'
    assert sha(S/'round1/C/round2/proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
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
def detail(d,train,ev):
    ga={}
    used=defaultdict(list)
    blocked=set()
    cycles=defaultdict(Counter)
    if train:
        for i in range(1,21):
            ga[i]=read(d/('gae%02d.json'%i))['data']
        for u in stream(d/'minibatches.jsonl'):
            for idx,v in zip(u['ids'],u['normalized'],strict=True):
                key=(u['cycle'],idx)
                if u['updated']:used[key].append(v)
                else:blocked.add(key)
    meta={r['case']:r for r in stream(d/('episodes.jsonl' if train else 'results.jsonl'))}
    cases={c['id']:c for c in ev}
    episodes=[]
    adv=defaultdict(list)
    stats=Counter()
    for case,rows in itertools.groupby(stream(d/('steps.jsonl' if train else 'eval_steps.jsonl')),key=lambda r:r['case']):
        guard()
        r=meta[case]
        c=r['manifest'] if train else cases[case]
        rows=list(rows)
        assert len(rows)==r['length']<= (1024 if train else c['cap'])
        valid=c['d']<=.15
        streak=0
        chains=[]
        count=Counter()
        brake=0
        for j,z in enumerate(rows):
            assert z['seed']==c['noise'] and z['tick']==10*(j+1)
            assert z['distance_start']==(rows[j-1]['distance'] if j else z['distance_start'])
            if not j:assert abs(z['distance_start']-c['d'])<1e-12
            flags=[int(valid)]
            events={e['t']:e['bad'] for e in z['events']}
            for t in range(10*j+1,10*j+11):
                if t in events:valid=not events[t]
                flags.append(int(valid))
                if flags[-1] and flags[-2]:streak+=1
                elif streak:
                    chains.append(streak)
                    streak=0
            assert valid==(not z['bad'])
            n=sum(a and b for a,b in zip(flags,flags[1:]))
            if 'I' in z:
                assert flags==z['I'] and n/10==z['D_t']
                assert z['b']==(0 if z['term'] else .005*max(0,1-z['distance_start']/.15)*(n/10))
            assert (n==10)==(z['hold']!=None and z['hold']<=z['tick']-10)
            brake=brake+1 if slow(z['target']) and z['d0']>.15 else 0
            count['brake_run']=max(count['brake_run'],brake)
            paid=z['b']>0
            lost=any(e['lost'] for e in z['events'])
            count.update(intervals=n,mid=int(0<n<10),single=int(any(flags) and not n),paid=int(paid),lost=int(lost),
                         paid_lost=int(paid and lost),full=int(n==10),b=z['b'],lost_b=z['b'] if lost else 0,
                         zone=int(z['distance_start']<=.15),positive_step=int(z['pre_bootstrap']>0))
            if train:
                i=z['cycle']
                key=(i,z['index'])
                vals=used.get(key,[])
                ct=cycles[i]
                ct.update(steps=1,episodes=int(j==0),zone=int(z['distance_start']<=.15),paid=int(paid),b=z['b'],r0=z['r0'],abs_r0=abs(z['r0']),intervals=n,covered=int(bool(vals)),paid_used=int(paid and bool(vals)),paid_visits=len(vals) if paid else 0,paid_blocked=int(paid and key in blocked),paid_blocked_only=int(paid and key in blocked and not vals))
                for tag,cond in [('paid',paid),('lost',lost),('full',n==10),('mid',0<n<10),('valid_end',valid),('paid_lost',paid and lost),('paid_keep',paid and not lost),('no_interval_zone',not n and z['distance_start']<=.15)]:
                    if cond:
                        adv[tag].append(ga[i][key[1]][1])
                        if vals:
                            adv[tag+'_norm_id'].append(st.fmean(vals))
                            adv[tag+'_norm_visit'].extend(vals)
        if streak:chains.append(streak)
        assert sum(chains)==count['intervals'] and max(chains,default=0)==rows[-1]['longest']
        entry=r['entries'][0]['t']/100 if r['entries'] else None
        entered=entry is not None
        if train:cycles[i]['paid_eps']+=int(bool(count['paid']))
        stats.update(entered=int(entered),early=int(count['brake_run']>=10),stationary=int(r['path']<.1),far_stop=int(not entered and r['path']<.1),rotation=int(r['turn']>=2*math.pi),positive=int(r['end']!='goal' and r['return_to_date']>0),reentries=r['reentries'],repeated_loss=int(len(r['lost'])>=2),episodes_paid_loss=int(count['paid_lost']>0))
        episodes.append(dict(case=case,k=c['k'],entry=entry,after=r['seconds']-entry if entered else None,end=r['end'],seconds=r['seconds'],censored=r['censored'],chains=chains,longest=max(chains,default=0),**count))
    assert len(episodes)==len(meta)
    def agg(es):
        cs=[x for r in es for x in r['chains']]
        return dict(episodes=len(es),with_interval=sum(bool(r['chains']) for r in es),with_b=sum(r['paid']>0 for r in es),
            intervals=sum(cs),chains=len(cs),longest=max(cs,default=0),by_length={n:[sum(v>=n for v in cs),sum(r['longest']>=n for r in es)] for n in (10,20,50,100)},
            ends=Counter(r['end'] for r in es),sums={k:sum(r[k] for r in es) for k in ['paid','b','lost_b','mid','single','paid_lost','positive_step']},
            timing={k:compact([r[k] for r in es if r[k]!=None]) for k in ['entry','after','seconds']})
    outlier=max(episodes,key=lambda r:(r['longest'],r['intervals']))
    if train:
        for i,ct in cycles.items():
            assert ct['steps']==1024
            ct['density']=ct['paid']/1024
            ct['mean_b_paid']=ct['b']/ct['paid'] if ct['paid'] else None
            ct['paid_repeat']=ct['paid_visits']-ct['paid_used']
    return dict(stats=stats,overall=agg(episodes),outlier=outlier,without=agg([r for r in episodes if r!=outlier]),cycles=cycles,
                by_direction={k:agg([r for r in episodes if r['k']==k]) for k in sorted({r['k'] for r in episodes})},
                by_end={k:agg([r for r in episodes if r['end']==k]) for k in sorted({r['end'] for r in episodes})},
                by_group={} if train else {k:agg([r for r in episodes if r['case'][0]==k]) for k in 'HJEN'},
                advantages={k:dict(**compact(v),positive=sum(x>0 for x in v)) for k,v in adv.items()},episodes=episodes)
def main():
    guard()
    h=E/'round1'
    a=h/'B'
    b=O/'D'
    assert sha(O/'lock.sha256')==sys.argv[2]
    for f in ['Acases.jsonl','eval.json']:
        assert sha(h/f)==sha(O/f)
    ev=read(O/'eval.json')
    data={}
    report={}
    for label,d in [('B',a),('D',b)]:
        data[label]=list(stream(d/'results.jsonl'))
        assert [r['case'] for r in data[label]]==[x['id'] for x in ev]
        for r in stream(d/'eval_steps.jsonl'):
            c=ev[r['attempt']-1]
            assert r['seed']==c['noise'] and r['case']==c['id'] and r['tick']==r['step']*10
        result=dict(train=phase(d,True),evaluation=phase(d,False),optimizer=optimizer(d),groups=groups(data[label]))
        if label=='B':
            prev=read(h/'metrics.json')['B']
            for k in result:assert result[k]==prev[k],k
        report[label]=result
        for name,train in [('learning',True),('cases',False)]:
            result[name]=detail(d,train,ev)
    report['D_vs_B']=pair(data['B'],data['D'])
    report['miss']=[x['case'] for x,y in zip(data['B'],data['D']) if x['entered'] and not y['entered']]
    report['repro']=dict(initial=read(a/'initial.json')==read(b/'initial.json'),
        first=compare(stream(a/'steps.jsonl'),stream(b/'steps.jsonl'),['arm','pre_bootstrap','b'],1024),
        first_batch=compare(stream(a/'minibatches.jsonl'),stream(b/'minibatches.jsonl'),['adv','normalized','loss'],1))
    put(O/'metrics.json',json.dumps(report,ensure_ascii=False,allow_nan=False))
if __name__=='__main__':main()
