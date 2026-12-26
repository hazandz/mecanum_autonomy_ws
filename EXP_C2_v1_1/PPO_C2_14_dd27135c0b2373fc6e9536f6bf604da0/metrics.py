import time,resource,os,hashlib,sys,shutil,json,sqlite3
from pathlib import Path
R,S,E,P,W,O=map(lambda k:Path(os.environ[k]),'RSEPWO')
def elapsed():return max(time.clock_gettime(7)-89955,time.monotonic()-87263)
def guard(reserve=180):
    assert 0<elapsed()<1800-reserve and resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<2097152
    assert shutil.disk_usage(R).free>2**31
    for d in R,W,O:
        assert d.resolve()==d
def sha(p):
    assert p.resolve()==p and p.is_relative_to(R)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def verify():
    for f,d,n in [(E/'manifest.sha256','bb5741c85f86b73edbecdc1a2192ebfeb4938e32e73c7d4b96dcdfacd3da08a0',262),(E/'round1/lock.sha256','57d5f13d33e0afb8123c314b37e7e9b6d2750fa3ba8bda2fb0107b4e0e5693bd',53),(P/'manifest.sha256','4589873f0dc0cbc187d22fe9ca58d217baeb238dc1d18625ebd1cf45b63db982',288)]:
        assert sha(f)==d
        rows=f.read_text().splitlines()
        assert len(rows)==n
        for row in rows:
            guard(45)
            h,p=row.split('  ',1)
            assert sha(R/p)==h,p
        print(n,d,elapsed())
    assert sha(E/'round1/metrics.json')=='3244eade3f6e86233982537fc1cdbdef2a90c80fe77b7b8d344079378b62d0e9'
    assert sha(E/'round1/B/ck20/model.zip')=='72a21efd7966b694a35552a9121c5bed9cc711edbd9bec6b238eccdd98dda328'
    assert sha(S/'round1/C/round2/proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
    assert sha(P/'P1_2/ck50/model.zip')=='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
from pathlib import Path
def put(p,data):
    guard()
    assert p.resolve()==p and (p.is_relative_to(W) or p.is_relative_to(O))
    with p.open('xb') as f:f.write(data.encode() if isinstance(data,str) else data)
import statistics as st,math,itertools
from collections import Counter,defaultdict
def read(f):return json.loads(f.read_bytes())
def stream(f):
    with f.open() as data:
        for l in data:
            assert elapsed()<1450 and resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<2097152
            yield json.loads(l)
def compact(xs):
    return dict(n=len(xs),mean=st.fmean(xs) if xs else None,median=st.median(xs) if xs else None,max=max(xs,default=None))
def slow(v):return math.hypot(*v[:2])<=.03 and abs(v[2])<=.05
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

def summarize(d,train,ev):
    episodes=list(stream(d/('episodes.jsonl' if train else 'results.jsonl')))
    meta={r['case']:r for r in episodes}
    cases={r['case']:r['manifest'] for r in episodes} if train else {c['id']:c for c in ev}
    assert list(meta)==list(cases) and len(meta)==len(episodes)
    info={}
    mat=Counter()
    acc=defaultdict(list)
    ids=defaultdict(list)
    dirs=defaultdict(Counter)
    phasecount=Counter()
    gdata={}
    if train:
        for i in range(1,21):gdata[i]=read(d/('gae%02d.json'%i))['data']
    visited=set()
    groups=itertools.groupby(stream(d/('steps.jsonl' if train else 'eval_steps.jsonl')),lambda r:r['case'])
    for case,rows in groups:
        guard()
        assert case not in visited
        visited.add(case)
        c=cases[case]
        m=meta[case]
        rr=list(rows)
        assert m['length']==len(rr) and rr[-1]['cutoff']==m['censored']
        if not train:assert len(rr)<=c['cap'] and (not m['censored'] or len(rr)==c['cap'])
        entry=m['entries'][0]['t'] if m['entries'] else None
        start=0 if c['d']<=.15 else None
        hold=[]
        a=Counter()
        prev=None
        partial=False
        streak=mx=outside=brake=0
        lastT=False
        before=(0,0,0)
        for n,r in enumerate(rr,1):
            t=n*10
            assert r['seed']==c['noise'] and r['tick']==t and r['health']
            if not train:assert ev[r['attempt']-1]==c and r['step']==n and r['raw']==r['mean']
            if prev:assert prev['next_obs']==r['obs'] and prev['distance']==r['distance_start']
            assert len(r['obs'])==81 and len(r['next_obs'])==81
            if not prev:assert abs(c['d']-r['distance_start'])<1e-12
            u=r['target']
            assert u==[min(1.,max(-1.,x))*y for x,y in zip(r['raw'],[.25,.2,.8])]
            zone=r['distance_start']<=.15
            held=start is not None
            lost=False
            for e in r['events']:
                if e['bad'] and start is not None:
                    assert e['lost']
                    hold.append([start,e['t']-1])
                    start=None
                    lost=True
                elif not e['bad'] and start is None:start=e['t']
            assert r['hold']==start
            full=start is not None and start<=t-10
            if partial and not full:a['transient']+=1
            partial=start is not None and not full
            a['full']+=full
            a['partial']+=partial
            a['lost']+=lost
            T,V=slow(u),slow(r['v'])
            if prev:
                a['reverse_xy']+=sum(x*y for x,y in zip(u[:2],prev['target'][:2]))<0
                a['reverse_w']+=u[2]*prev['target'][2]<0
                a['switch_T']+=T!=lastT
            lastT=T
            a['cross_d']+=zone!=(r['distance']<=.15)
            a['edge_slow']+=abs(r['distance']-.15)<=.01 and V
            outside=outside+1 if not zone and T else 0
            brake=max(outside,brake)
            a['b']+=r['b']
            a['steps']+=1
            a['goal']+=r['bonus']
            a['cutoff']+=r['cutoff']
            a['horizon']+=r['trunc']
            if zone:
                cell=('T+' if T else 'T-')+('V+' if V else 'V-')
                mat[cell]+=1
                a['zone']+=1
                a['T']+=T
                a['V']+=V
                a['held']+=held
                a['held_T']+=held and T
                streak=streak+1 if T else 0
                mx=max(mx,streak)
                def speed(v):return max(math.hypot(*v[:2])/.03,abs(v[2])/.05)
                impossible=not slow([max(0.,abs(v)-delta) for v,delta in zip(before,[.05,.05,.1])])
                braking=impossible and speed(u)<speed(before)
                a['impossible']+=impossible
                a['brake']+=braking
                a['brake_T']+=braking and T
                a['impossible_T']+=impossible and T
                bearing=round(math.atan2(r['obs'][73],r['obs'][74])*4/math.pi)%8
                for k in ['obs'+str(bearing),'k'+str(c['k'])]:
                    dirs[k].update(dict(zone=1,T=int(T),V=int(V),full=int(full),b=r['b']))
                for k in ['mean','raw','target','issued','measured','v']:
                    v=r[k] if k not in ('mean','raw') else [x*y for x,y in zip(r[k],[.25,.2,.8])]
                    acc[k+'_xy'].append(math.hypot(*v[:2]))
                    acc[k+'_w'].append(abs(v[2]))
                    a[k+'_slow']+=slow(v)
                key=(r['cycle'],r['index']) if train else (case,n)
                for k,test in [('zone',True),(cell,True),('T+',T),('lost',lost),('full',full),('held',held),('late',T and not V),('brake',braking),('paid_break',lost and r['b']>0)]:
                    if test:ids[k].append((key,r['b']))
            else:streak=0
            before=r['v']
            prev=r
        if start is not None:hold.append([start,t])
        lengths=[y-x for x,y in hold]
        assert max(lengths,default=0)==r['longest']==round(100*m['longest_s'])
        assert m['goal']==a['goal'] if not train else (m['end']=='goal')==a['goal']
        assert abs(m['b_sum']-a['b'])<1e-10
        a['positive']=sum(x>0 for x in lengths)
        a['zero']=lengths.count(0)
        a['intervals']=sum(lengths)
        a['early_brake']=brake>=10
        a['turn_2pi']=m['turn']>=2*math.pi
        a['positive_non_goal']=m['return_to_date']>0 and not a['goal']
        a['edge_stop']=abs(r['distance']-.15)<=.01 and slow(r['v'])
        a['reentries']=m['reentries']
        first=rr[0]['target']
        info[case]=dict(k=c['k'],t0=math.hypot(*first[:2]),w0=abs(first[2]),first_loss=m['lost'][0]['t'] if m['lost'] else None,
             entry=entry,post=None if entry is None else t-entry,holds=hold,longest=max(lengths,default=0),target_run=mx,end=m['end'],counts=a)
        phasecount.update(a)
    assert visited==set(meta)
    opt={}
    if train:
        z=defaultdict(list)
        blocked=set()
        n=0
        for x in stream(d/'minibatches.jsonl'):
            assert x['adam_before']==n and x['blocked']==(x['kl']>.03) and x['updated']!=x['blocked']
            n+=x['updated']
            assert x['adam_after']==n
            i=x['cycle']
            for j,av,norm,ratio in zip(x['ids'],x['adv'],x['normalized'],x['ratio'],strict=True):
                assert gdata[i][j][1]==av
                if x['updated']:z[i,j].append((norm,ratio))
                else:blocked.add((i,j))
        missing={(i,j) for i in gdata for j in range(1024)}-set(z)
        opt=dict(blocked_only=sorted(missing&blocked),unseen=sorted(missing-blocked),blocked_any=sorted(blocked))
        ids['all']=[((i,j),0) for i in gdata for j in range(1024)]
    split={}
    for k,items in ids.items():
        guard()
        idx=[key for key,_ in items]
        b=math.fsum(v for _,v in items)
        sub=dict(n=len(items),paid=sum(v>0 for _,v in items),b=b,share=b/phasecount['b'] if phasecount['b'] else None)
        if k in ['lost','late','T-V+','paid_break']:sub['ids']=items
        if train:
            real=[key for key in idx if key in z]
            uses=[(key,v,r) for key in real for v,r in z[key]]
            sub.update(adv=compact([gdata[i][j][1] for i,j in idx]),adv_real_id=compact([gdata[i][j][1] for i,j in real]),
              adv_visit=compact([gdata[i][j][1] for (i,j),_,_ in uses]),z_id=compact([st.fmean(v for v,_ in z[key]) for key in real]),
              z_visit=compact([v for _,v,_ in uses]),clip_pos=sum(v>0 and r>1.2 for _,v,r in uses),clip_neg=sum(v<0 and r<.8 for _,v,r in uses))
        split[k]=sub
    drop={}
    for key in ('positive','intervals','T','b','full'):
        top=max(info,key=lambda x:info[x]['counts'][key])
        rest=[x for k,x in info.items() if k!=top]
        drop[key]=dict(top=top,amount=info[top]['counts'][key],contributors=sum(x['counts'][key]>0 for x in info.values()),remaining=sum(x['counts'][key] for x in rest),longest=max(x['longest'] for x in rest),T=sum(x['counts']['T'] for x in rest),zone=sum(x['counts']['zone'] for x in rest))
    return dict(episodes=info,counts=phasecount,ends=Counter(m['end'] for m in episodes),matrix=mat,directions=dirs,signals={k:compact(v) for k,v in acc.items()},split=split,coverage=opt,drop=drop,
      time_ticks={g:{k:compact([x[k] for case,x in info.items() if x[k]!=None and (g=='all' or g==case[0])]) for k in ['entry','post','longest']} for g in (['all'] if train else ['all',*'HJEN'])})
def screen(g,s):
    h=[x for case,x in s['episodes'].items() if case[0]=='H']
    assert len(h)==8 and all(x['holds'][0][0]==0 for x in h)
    a,b=[sum(x['holds'][0][1]>=t for x in h) for t in (10,20)]
    g.update(H10=a,H20=b,screen=a>=4 and b>=3 and min(g[x]['entered'] for x in 'EN')>=14)
def fixture():
    import pytest
    d=E/'round1/B'
    data=list(stream(d/'results.jsonl'))
    g=groups(data)
    ev=read(O/'eval.json')
    t=summarize(d,True,ev)
    v=summarize(d,False,ev)
    screen(g,v)
    assert (g['H10'],g['H20'],g['level'])==(0,0,'M0')
    assert t['matrix']['T+V+']==93 and t['matrix']['T+V-']==9 and t['matrix']['T-V+']==82
    assert t['counts']['positive']==229 and v['counts']['positive']==77 and v['counts']['T']==3
    assert t['counts']['impossible']==7249 and t['counts']['brake']==2743
    assert optimizer(d)['coverage']==20352
    assert pair(data,data)['all']['count']['tie']==48
    with pytest.raises(AssertionError):pair(data,data[::-1])
    for i,x in enumerate(list(v['episodes'].values())[:8]):
        x['holds']=[[0,20 if i<3 else 10 if i==3 else 9],[30,100]]
    screen(g,v)
    assert g['screen']
    v['episodes']['H00']['holds'][0][1]=19
    screen(g,v)
    assert not g['screen']
    print('Đối chiếu B C2-13, ID, sàng lọc và ghép cặp đạt')
def main():
    verify()
    H=E/'round1'
    a=H/'B'
    b=O/'T'
    assert sha(O/'eval.json')==sha(H/'eval.json') and sha(O/'Acases.jsonl')==sha(H/'Acases.jsonl')
    ev=read(O/'eval.json')
    assert read(a/'initial.json')==read(b/'initial.json')
    comp=compare(stream(a/'steps.jsonl'),stream(b/'steps.jsonl'),['arm','pre_bootstrap','b'],1024)
    assert not comp['diff'] and comp['count']==1024
    report=dict(first=comp)
    data=[]
    for d in [a,b]:
        guard()
        rs=list(stream(d/'results.jsonl'))
        assert [x['case'] for x in rs]==[c['id'] for c in ev]
        data.append(rs)
        g=groups(rs)
        t=summarize(d,True,ev)
        v=summarize(d,False,ev)
        screen(g,v)
        report[d.name]=dict(groups=g,train=t,eval=v,optimizer=optimizer(d))
    report['T_vs_B']=pair(*data)
    put(O/'metrics.json',json.dumps(report,ensure_ascii=False,allow_nan=False))
if __name__=='__main__':main()
