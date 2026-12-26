"""Fixture-only workflow. One lock, immutable outputs, write-ahead checkpoints."""
from base import *
import fixture as f,live

def live_pin():
    keep=('src/base.py','src/fixture.py','src/live.py','src/workflow.py','src/policy.json',
          'src/audit.json','src/implement.json','fixture/spec.json','fixture/private.json')
    return digest({k:sha(safe(Z/k)) for k in keep})


def directory(st):
    require(uuid.UUID(st['task']).hex==st['task'],'task')
    return safe(E/st['task'],(E,))


def check(st):
    require(st and st['pending'] is None and st['phase'] in ('READY','SAFE_STOP','COMPLETED'),
            'RECONCILE_ONLY')
    require(st['policy']==P and st['source']==live_pin() and st['candidate']==[SHA,TREE]
            and st['scope']==policy()['scope'],'pin drift')
    require(all(type(n) is int and 0<=n<=2 for n in st['counters'].values())
            and all(st['counters'].get(k,0)>=n for k,n in data(E/'baseline.json')['control'].items()),
            'counter drift')
    records=[]
    for path,h in st['refs'].items():
        item=safe(directory(st)/path,(directory(st),))
        require(sha(item)==h,'evidence drift')
        if path.endswith('.peer.json') and 'result' in data(item):
            peer=data(item)
            require(peer['transport']=='CODEX_EXEC' and peer['stats']['exit']==0 and
                    peer['binding']['task']==st['task'] and peer['binding']['policy']==P and
                    all(peer['result'][k]==v for k,v in peer['binding'].items()),'session evidence')
            records.append((peer['stats']['start'],peer['session']))
    require([x[1] for x in sorted(records)]==st['sessions'] and
            len(set(st['sessions']))==len(records),'session substitution')
    if st['phase'] in ('SAFE_STOP','COMPLETED'):
        require(st['next'] in ('FINAL_VERIFY','REVIEW_ONLY') and len(st['approved'])>=1,
                'phase drift')
        for entry in st['approved']:
            a=data(directory(st)/entry['audit'])
            require(a['verdict']=='PASS' and not a['findings'] and a['session_identity'] in st['sessions']
                    and a['implementation_session_reference'] in st['sessions']
                    and a['session_identity']!=a['implementation_session_reference']
                    and a['candidate_digest']==st['refs'][entry['path']] and
                    a['snapshot_digest']==st['refs'][entry['freeze']] and a['policy_digest']==P and
                    a['task_id']==st['task'] and a['role']=='AUDITOR','audit chain')


def begin(j,s,op):
    clock(s['progress'])
    require(s['recoveries']<=2 and all(n<=2 for n in s['counters'].values()),'budget')
    require(s['pending'] is None and s['source']==live_pin(),'operation uncertain')
    s.update(pending=op,operation=uuid.uuid4().hex,resources=resources(),
             remaining_seconds=int(LIMIT-time.time()),next='RECONCILE_ONLY')
    j.save(s)


def finish(j,s,phase='ACTIVE',next_step='CONTINUE_IN_PROCESS'):
    s.update(pending=None,phase=phase,next=next_step,progress=time.time())
    j.save(s)


def keep(s,name,value):
    s['refs'][name]=write(directory(s)/name,value)
    return s['refs'][name]


def stage(j,s,rules,name,origin):
    begin(j,s,'PUBLIC_TEST')
    path=name+'-validator.py'
    candidate=keep(s,path,f.render(rules))
    spec=data(Z/'fixture/spec.json')
    result=f.test(directory(s)/path,rules,spec['public'])
    test=keep(s,name+'.public.json',result)
    require((result['stats']['exit']==1)==(name=='initial'),'unexpected public test')
    freeze=name+'.freeze.json'
    snap=keep(s,freeze,dict(label=policy()['label'],task=s['task'],candidate=candidate,
              origin=origin,public=test,spec=sha(Z/'fixture/spec.json'),policy=P,source=s['source']))
    s.update(snapshot=snap,path=path,freeze=freeze,rules=rules,public=test,origin=origin)
    finish(j,s)


def peer(j,s,role,name,feedback=None):
    begin(j,s,role)
    ctx=dict(spec=data(Z/'fixture/spec.json'),source=f.render(s['rules']).decode(),
             filename='validator.py',options=f.OPTIONS,freeze=data(directory(s)/s['freeze']),
             public_test=data(directory(s)/(s['freeze'].split('.')[0]+'.public.json')))
    if feedback:ctx['confirmed_failure']=feedback
    binding=dict(role=role,task=s['task'],nonce=s['operation'],snapshot=s['snapshot'],
                 policy=P,candidate=s['refs'][s['path']],implementation_session=s['origin'],evidence=s['public'])
    log=name+'.peer.json'
    require(all(sha(safe(directory(s)/k,(directory(s),)))==v for k,v in s['refs'].items()),
            'drift before dispatch')
    record=live.invoke(binding,ctx,s['sessions'],directory(s)/log)
    require(s['source']==live_pin() and all(sha(safe(directory(s)/k,(directory(s),)))==v
            for k,v in s['refs'].items()),'drift during audit')
    s['refs'][log]=sha(directory(s)/log)
    s['refs'][name+'.peer.events']=sha(directory(s)/(name+'.peer.events'))
    s['sessions'].append(record['session'])
    s['role']=role
    finish(j,s)
    return record


def adjudicate(s,record,name):
    a=record['result']
    require(a['role']=='AUDITOR' and a['checks'] and a['witnesses'] and
            a['implementation_session']!=record['session'],'no independent work')
    rows=[[x[k] for k in ('cases','candidate','complete','expected')] for x in a['witnesses']]
    require(all(f.expected(x) is x[3] for x in rows),'oracle disagrees')
    out=f.test(directory(s)/s['path'],s['rules'],rows)
    key=name+'.witness.json'
    if key in s['refs']:
        saved=data(directory(s)/key)
        require(all(saved[k]==out[k] for k in ('cases','actual','sha')) and
                sha(directory(s)/key)==s['refs'][key],'different previous witness')
        witness=s['refs'][key]
    else:
        witness=keep(s,key,out)
    failed=[i for i,row in enumerate(rows) if row[3]!=out['actual'][i]]
    findings=[]
    for i,x in enumerate(a['findings']):
        n=x['example']
        require(n in failed and x['severity'] in ('BLOCKER','MAJOR'),'unconfirmed finding')
        findings.append(dict(finding_id=name+str(i),severity=x['severity'],
           stable_root_cause='fixture-validator',affected_file='validator.py',
           affected_behavior=x['behavior'],reproducible_counterexample=rows[n][:3],
           expected_result=rows[n][3],observed_result=out['actual'][n],
           evidence_reference=witness,required_correction=x['correction']))
    verdict=a['verdict']
    # The witness schema has a boolean field. Resolve this one scope limitation
    # independently without changing the original auditor response.
    if verdict=='PASS' and a['limitations']:
        private=data(Z/'fixture/private.json')['checks']
        require(any(x[2]==1 and type(x[2]) is int for x in private) and
                any(type(x[2]) is str for x in private),'missing non-bool checks')
        extra=f.test(directory(s)/s['path'],s['rules'],private)
        keep(s,name+'.independent.json',extra)
        require(extra['stats']['exit']==0 and all('bool' in x.lower() and
                ('witness' in x.lower() or 'schema' in x.lower()) for x in a['limitations']),
                'limitation requires review')
    require((verdict=='PASS' and not failed and not findings) or
            (verdict=='REVISE' and findings),'unresolved verdict')
    audit=name+'.audit.json'
    keep(s,audit,dict(schema_version=2,task_id=s['task'],audit_id=a['nonce'],
         auditor_identity=policy()['cli'],role=a['role'],session_identity=record['session'],
         candidate_digest=a['candidate'],snapshot_digest=a['snapshot'],policy_digest=P,
         implementation_session_reference=a['implementation_session'],reviewed_files=[s['path']],
         checks_performed=a['checks'],counterexamples=rows,evidence_references=[witness,s['public']],
         findings=findings,limitations=a['limitations'],verdict=verdict,
         started_at=record['stats']['start'],finished_at=record['stats']['end'],label=policy()['label']))
    if verdict=='PASS':
        s['approved'].append(dict(path=s['path'],audit=audit,freeze=s['freeze']))
    return findings


def reserve(s):
    n=s['counters'].get('fixture-validator',0)
    require(n<2,'BLOCKED_CORRECTIVE_LIMIT')
    s['counters']['fixture-validator']=n+1


def cycle(j,s,prefix):
    for i in range(3):
        name=prefix+str(i)
        record=peer(j,s,'AUDITOR',name+'-audit')
        begin(j,s,'VERIFY_AUDIT')
        findings=adjudicate(s,record,name)
        if not findings:
            finish(j,s)
            return
        reserve(s)
        finish(j,s)
        res=peer(j,s,'IMPLEMENTATION',name+'-corrective',findings)
        stage(j,s,res['result']['changes'],name+'-repair',res['session'])
        rows=[x['reproducible_counterexample']+[x['expected_result']] for x in findings]
        reg=f.test(directory(s)/s['path'],s['rules'],rows)
        keep(s,name+'.retest.json',reg)
        require(reg['stats']['exit']==0,'counterexample persists')
    raise Blocked('corrective limit')


def start(j):
    require(j.read() is None,'existing task: reconcile only')
    prior=data(Z/'state/current.json')['state']
    require(sha(safe(Z/'state/current.json'))=='e619f971276280ee6e7dcf01d3dcd007a6f9ad24d84a1ea0d342cdeab00a485e' and
            sha(safe(E/'original-label/freeze.json'))=='71b79a2f3f3e2ebdd6c2ae5d6596257232c70cfe3ffff863f5a5c8e5eb4535fb',
            'budget inheritance')
    require(all(data(Z/'fixture'/name)['label']==policy()['label'] for name in ('spec.json','private.json')),
            'required labels')
    verify()
    task=uuid.uuid4().hex
    write(E/'labeled-dispatch.json',dict(task=task,source=live_pin(),policy=P,
            predecessor=prior['task'],label=policy()['label'],start=time.time()))
    (E/task).mkdir()
    now=time.time()
    clock(START)
    st=dict(task=task,scope=policy()['scope'],policy=P,source=live_pin(),candidate=[SHA,TREE],
            phase='READY',next='BASELINE',pending=None,progress=now,resources=resources(),
            counters=dict(prior['counters'],label=1),sessions=[],approved=[],refs={},recoveries=prior['recoveries'])
    j.save(st)
    keep(st,'isolation.json',f.isolation())
    stage(j,st,f.BAD,'initial','BASELINE')
    return flow(j,st)


def flow(j,st):
    res=peer(j,st,'IMPLEMENTATION','main'+str(st['recoveries']))
    return after_proposal(j,st,res)


def after_proposal(j,st,res):
    stage(j,st,res['result']['changes'],'main',res['session'])
    cycle(j,st,'primary')
    return inject(j,st,res['session'])


def inject(j,st,first):
    if st['counters'].get('fixture-validator')==1:
        stage(j,st,f.FAULT,'injected',first)
        bad=f.test(directory(st)/st['path'],st['rules'],data(Z/'fixture/private.json')['checks'])
        keep(st,'injected.red.json',bad)
        require(bad['stats']['exit']==1,'no fault')
        cycle(j,st,'injection')
    finish(j,st,'SAFE_STOP','FINAL_VERIFY')
    return st


def resume(j):
    verify()
    st=j.read()
    check(st)
    if st['phase']=='COMPLETED':return st
    require(st['phase']=='SAFE_STOP','unknown side effect')
    begin(j,st,'FINAL_VERIFY')
    for i,entry in enumerate(st['approved']):
        path=directory(st)/entry['path']
        session=data(directory(st)/entry['audit'])['implementation_session_reference']
        rules=next(data(directory(st)/k)['result']['changes'] for k in st['refs']
                   if k.endswith('.peer.json') and data(directory(st)/k).get('session')==session)
        result=f.test(path,rules,data(Z/'fixture/private.json')['checks'])
        keep(st,'hidden'+str(i)+'.json',result)
        require(result['stats']['exit']==0,'hidden acceptance')
    require(st['counters'].get('fixture-validator',0)==2,'no corrective evidence')
    finish(j,st,'COMPLETED','REVIEW_ONLY')
    check(st)
    return st
