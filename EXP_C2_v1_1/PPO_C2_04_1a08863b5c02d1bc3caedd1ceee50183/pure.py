def convert(x):
    if isinstance(x,(np.ndarray,np.generic)):return x.tolist()
    raise TypeError(type(x))
def js(x):return json.dumps(x,ensure_ascii=False,allow_nan=False,default=convert,separators=(',',':'))
def bind(c):
    data=(tuple(c['pose']),tuple(c['goal']))
    assert p.CASES.setdefault(c['id'],data)==data
def check_obs(o):
    assert o.shape==(81,) and o.dtype==np.float32
    assert (np.abs(o)<=1).all() and (o[:73]>=0).all()
def velocity(old,target,n):
    with localcontext(prec=160):
        v=old
        for _ in range(n):
            v=tuple(float(min(Decimal(str(x))+d,max(Decimal(str(x))-d,Decimal(str(y)))))
                    for x,y,d in zip(v,target,[Decimal('.005'),Decimal('.005'),Decimal('.01')]))
        return v
def events(old,s,target):
    active=old.diag.active
    fast=old.diag.fast
    down=old.diag.down
    entries=[]
    for t,bad in s.diag.events[len(old.diag.events):]:
        v=velocity(old.v,target,t-old.tick)
        if 'nhanh' in active and 'nhanh' not in bad:down=t
        kind=None
        if not bad:
            kind='luôn chậm' if not fast else ('hạ tốc' if down is not None and t-down<=100 else 'chậm từ trước')
        entries.append(dict(t=t,bad=bad,v=v,entry='xa' in active and 'xa' not in bad,
                            lost=not active and bool(bad),kind=kind))
        active=bad
        fast=fast or 'nhanh' in bad
    return entries
def record(e,old,before,a,o,r,term,trunc,info):
    check_obs(o)
    s=e.state
    target=p.decode(a)
    assert s.tick==old.tick+10 and s.tick<=12000 and s.epoch==old.epoch
    assert s.done==(term or trunc) and not (term and trunc)
    assert trunc==(info['reason']=='horizon') and info['raw']==r==math.fsum(info['parts'].values())
    assert set(info)=={'raw','parts','reason','tick'} and info['tick']==s.tick
    eq(o[75:],np.r_[s.measured/p.V,s.issued/p.V].astype('f'))
    d=s.diag
    return dict(case=e.case,seed=e.noise_seed,epoch=s.epoch,tick=s.tick,obs=before,action=a.copy(),
        target=target,issued=s.issued,measured=s.measured,v=s.v,pose=s.p,estimate=s.estimate,
        distance=s.distance,minimum=d.minimum,path=d.path,lateral=d.lateral,aligned=d.aligned,
        entries=d.entries,events=events(old,s,target),hold=d.start,longest=d.longest,bad=d.active,
        saturation=s.saturation,health=True,term=term,trunc=trunc,info=dict(info),next_obs=o.copy())
def total(rows):
    return {k:math.fsum(r['info']['parts'][k] for r in rows) for k in rows[0]['info']['parts']}
def summary(rows,c):
    r=rows[-1]
    end=r['info']['reason'] or 'COLLECTION_CUTOFF'
    n=len(rows)
    assert r['tick']==n*10 and all(x['case']==c['id'] for x in rows)
    events=[e for x in rows for e in x['events']]
    entries=[e for e in events if e['entry']]
    assert len(entries)==r['entries']
    turn=sum(abs(b-a) for a,b in zip([c['pose'][2]]+[x['pose'][2] for x in rows[:-1]],[x['pose'][2] for x in rows]))
    parts=total(rows)
    return dict(case=c['id'],end=end,episode_complete=end!='COLLECTION_CUTOFF',censored=end=='COLLECTION_CUTOFF',
        length=n,seconds=n*.1,parts=parts,return_to_date=math.fsum(x['info']['raw'] for x in rows),
        initial=c['d'],minimum=r['minimum'],final=r['distance'],progress=c['d']-r['distance'],
        path=r['path'],turn=turn,ratio=r['lateral']/r['path'] if r['path'] else None,aligned=r['aligned'],
        clipping=np.mean([np.abs(x['raw'])>1 for x in rows],axis=0),
        clip_any=np.mean([np.any(np.abs(x['raw'])>1) for x in rows]),
        measured_sat=np.array(r['saturation'])/n,issued_sat=np.mean([np.abs(x['issued'])>=p.V for x in rows],axis=0),
        entries=entries,reentries=max(0,len(entries)-1),longest_s=r['longest']*.01,
        lost=[e for e in events if e['lost']],holds=[e for e in events if e['kind']])
def actor(m):
    h=hashlib.sha256()
    for k,x in m.policy.state_dict().items():
        assert th.isfinite(x).all()
        if 'policy_net' in k or 'action_net' in k:h.update(k.encode()+x.numpy().tobytes())
    return h.hexdigest()
def aggregate(group):
        arms={}
        arm='Final'
        counts=Counter(r['end'] for r in group)
        agg={k:np.mean([r[k] for r in group],axis=0) for k in ['length','minimum','final','path','progress','seconds','return_to_date','clip_any','clipping','measured_sat','issued_sat','aligned','longest_s','turn']}
        agg['parts']={k:np.mean([r['parts'][k] for r in group]) for k in group[0]['parts']}
        agg['ratio']=np.mean([r['ratio'] for r in group if r['ratio'] is not None]) if any(r['ratio'] is not None for r in group) else None
        arms[arm]=dict(success=counts['goal'],attempted=len(group),valid=len(group),counts=counts,mean=agg,
            entries=sum(len(r['entries']) for r in group),reentries=sum(r['reentries'] for r in group),
            holds=Counter(e['kind'] for r in group for e in r['holds']),
            losses=Counter('+'.join(e['bad']) for r in group for e in r['lost']),
            early=[r['case'] for r in group if r['end']=='collision' and r['seconds']<=10],
            stationary=[r['case'] for r in group if r['path']<.1],
            rotation=[r['case'] for r in group if r['turn']>=2*math.pi],
            positive_non_goal=[r['case'] for r in group if r['return_to_date']>0 and r['end']!='goal'])
        return arms[arm]
