"""One authorized synthetic task. There is no recovery path to either model dispatch."""
import sys
from pathlib import Path
sys.path[:0] = ['/STATIC_AUDIT_HOME/b23-automation/auto02/corrective-r1/src',
                '/STATIC_AUDIT_HOME/b23-automation/auto02/src','/STATIC_AUDIT_HOME/b23-automation']
import time, uuid, hashlib
from base import (Z, E, S, safe, require, Blocked, digest, canonical, data, parse, sha,
                  checkpoint, rm, resources, inventory, verify, SHA, TREE)
import fixture, peer, gate
from gate import ROOT as R, SRC, PIN, config

LEGACY = '1026b8401ee701a3b03e1cdf06ff15c0b82ca52aaab57f500343c40a57ff2e84'
LABEL = 'SYNTHETIC_AUTO02_ONLY NO_RUNTIME_AUTHORITY NO_B23_ACCEPTANCE'
FIX = Z/'fixture'
TASK = R/'live'
STATE = R/'state'
PHASES = ['IMPLEMENTATION','PUBLIC_TEST','AUDITOR','INTEGRITY','VERIFY_AUDIT','COMPLETED_SYNTHETIC']


def tree(root):
    entries = list(root.rglob('*'))
    require(not any(p.is_symlink() for p in entries), 'alias')
    return {str(p.relative_to(root)):sha(safe(p,(root,))) for p in entries if not p.is_dir()}


def source():
    return {d+'/'+p:h for d in ('src','tests') for p,h in tree(R/d).items()}


def authority():
    cfg = config()
    path = R/'exception.json'
    require(sha(safe(path)) == cfg['exception'] and cfg['label']==LABEL and cfg['runtime'] is False,
            'scope changed')
    ex = data(path)
    require(ex['conservative_start']==peer.START and ex['consumed']==1 and
            sha(safe(R/'proof/baseline.json'))==ex['baseline'] and
            sha(safe(R/'proof/red.log'))==ex['red'], 'exception drift')
    require(digest(inventory())==LEGACY, 'legacy source drift')
    for p in (S, S/'exercise'):
        tip = p/'current.json'
        require(sha(safe(tip))==ex['predecessors'][data(tip)['state']['task']], 'legacy tip drift')
    require(sha(safe(Z/'manifests/source.json'))==LEGACY, 'legacy source manifest')
    manifest=Z/'manifests/evidence.json'
    expected=data(R/'proof/baseline.json')['delivery']['groups']['evidence']['digest']
    require(sha(safe(manifest))==expected,'legacy evidence manifest')
    prior=set(ex['legacy']['sessions'])
    for name,h in data(manifest).items():
        if name.endswith('.peer.json'):
            require(sha(safe(Z/name))==h, 'legacy receipt drift')
            sid=data(Z/name).get('session')
            if sid:
                prior.add(sid)
    return dict(ex,prior_sessions=sorted(prior))


def reserve(root, task, ex):
    require(root in (TASK,) or root.is_relative_to(R/'tmp'), 'root')
    require(not list(safe(root).iterdir()), 'exception already used')
    return peer.write(root/'claim.json', dict(task=task, exception=config()['exception'],
                      prior=ex['predecessors'], start=time.time(), label=LABEL))


class Journal(checkpoint.Journal):
    def __init__(self, path):
        self.directory = safe(path, (STATE,R/'tmp'))
        self.tip = self.directory/'current.json'


def record(j, st, phase):
    now = time.time()
    peer.clock(now)
    require(phase == PHASES[len(list(j.directory.glob('*.record')))], 'phase order')
    st.update(phase=phase, pending=None if phase==PHASES[-1] else phase,
              next={'VERIFY_AUDIT':'RESUME_VERIFY_ONLY','COMPLETED_SYNTHETIC':'REVIEW_ONLY'}.get(
                  phase,'RECONCILE_ONLY'), resources=resources(), at=now)
    j.save(st)


def verify_refs(root, st):
    require(sha(safe(root/'claim.json'))==st['claim'] and
            data(root/'claim.json')['task']==st['task'] and
            data(root/'claim.json')['exception']==config()['exception'], 'reservation')
    for k,h in st['refs'].items():
        require(sha(safe(root/k,(root,)))==h,'immutable drift '+k)
    require(digest(source())==st['source'] and digest(inventory())==LEGACY and st['policy']==PIN,
            'source/policy drift')


def stage(folder, st, initial, rules):
    name, public, freeze = ('initial.py','initial.public','initial.freeze') if initial else (
        'candidate/validator.py','public.json','freeze.json')
    path = folder/name
    spec = data(folder/'spec.json')
    candidate = peer.write(path, fixture.render(rules))
    result = peer.test(path, rules, spec['public'])
    ev = peer.write(folder/public, dict(result,task=st['task']))
    require(result['stats']['exit']==int(initial), 'public result')
    value = dict(label=LABEL, task=st['task'], source=st['source'], candidate=candidate,
                 inventory={'validator.py':candidate}, public=ev, policy=PIN, spec=sha(FIX/'spec.json'),
                 origin='BASELINE' if initial else st['sessions'][0])
    peer.write(folder/freeze,value)
    return tree(folder)


def request(folder, st, role):
    first = role=='IMPLEMENTATION'
    name, public, freeze = ('initial.py','initial.public','initial.freeze') if first else (
        'candidate/validator.py','public.json','freeze.json')
    ctx = dict(spec=data(folder/'spec.json'), source=safe(folder/name).read_text(),
               filename='validator.py', options=fixture.OPTIONS, freeze=data(folder/freeze),
               public_test=data(folder/public))
    binding = dict(role=role,task=st['task'],nonce=st['nonces'][role],snapshot=st['refs']['inputs/'+freeze],
                   policy=PIN,candidate=st['refs']['inputs/'+name],implementation_session=(
                   'BASELINE' if first else st['sessions'][0]), evidence=st['refs']['inputs/'+public])
    return binding,ctx


def transcript(folder, st, role, previous, known):
    key = 'implementation' if role=='IMPLEMENTATION' else 'audit'
    events = data(folder/(key+'.events'))
    response = data(folder/(key+'.json'))
    stream = events.pop('stream')
    req,ctx = request(folder,st,role)
    prompt = peer.prompt_for(req,ctx)
    stats = events['stats']
    pid,ticks,boot = stats['identity']
    require(type(pid) is int and pid>0 and type(ticks) is int and ticks>0 and boot==peer.BOOT and
            previous <= stats['start'] <= stats['end'] <= min(time.time(),peer.LIMIT)
            and type(stats['exit']) is int,'transport chronology')
    require(events['transport']=='CODEX_EXEC' and events['binding']==req and
            events['argv_digest']==digest(peer.plan(role)) and
            events['prompt_sha256']==hashlib.sha256(prompt).hexdigest() and
            safe(folder/(key+'.input')).read_bytes()==prompt, 'transport binding')
    decoded = peer.decode(b'\n'.join(map(canonical,stream)),stats,req,known)
    require(canonical(dict(events,**decoded))==canonical(response), 'receipt substitution')
    return response


def sessions(root, st, ex):
    folder = root/'inputs'
    known = list(ex['prior_sessions'])
    previous = data(root/'claim.json')['start']
    require(peer.START<=previous and len(st['sessions'])==2, 'chronology')
    first = transcript(folder, st, 'IMPLEMENTATION', previous, known)
    second = transcript(folder, st, 'AUDITOR', first['stats']['end'], known+[first['session']])
    require(first['stats']['identity']!=second['stats']['identity'] and
            [first['session'],second['session']]==st['sessions'], 'role substitution')
    require(fixture.render(first['result']['changes'])==safe(folder/'candidate/validator.py').read_bytes(),
            'unmediated edit')
    return second['result']


def anchor(st):
    files = {k[7:]:v for k,v in st['refs'].items() if k.startswith('inputs/')}
    return dict(task=st['task'],sessions=st['sessions'],nonce=st['nonces']['AUDITOR'],
                candidate=files['candidate/validator.py'],snapshot=files['freeze.json'],files=files,
                policy=PIN,source={k[4:]:v for k,v in source().items() if k.startswith('src/')},
                spec=data(Z/'manifests/source.json')['fixture/spec.json'],supervisor=st['source'])


def independent(folder, st):
    cmd = fixture.python_capsule()+['--ro-bind',str(folder),'/input','--ro-bind',str(SRC),'/source',
                                   '/usr/bin/python3','-IBS','/source/integrity.py']
    stats,out,err = peer._owned(cmd,peer.ENV,canonical(anchor(st)),15,32768)
    require(stats['exit']==0 and not err,'integrity verifier rejected')
    return parse(out)


def validate_integrity(row, st):
    a = anchor(st)
    expected = dict(version='r1.integrity.1',task=st['task'],candidate=a['candidate'],snapshot=a['snapshot'],
                    policy=PIN,files=a['files'],audit_session=st['sessions'][1],verified=True)
    require(canonical(row)==canonical(expected), 'incomplete verifier result')


def witnesses(a):
    return [[w[k] for k in ('cases','candidate','complete','expected')] for w in a['witnesses']]


def check_result(value, rows, candidate):
    require(canonical(value['cases'])==canonical(rows) and value['sha']==candidate and
            type(value['stats']['exit']) is int and value['stats']['exit']==0 and
            value['stderr']=='' and canonical(parse(value['stdout']))==canonical(value['actual']) and
            len(value['actual'])==len(rows)>0 and all(x is r[3] is fixture.expected(r)
            for x,r in zip(value['actual'],rows,strict=True)), 'oracle or execution mismatch')


def proofs(root, st, a):
    f = root/'inputs'
    h = st['refs']['inputs/candidate/validator.py']
    private = data(FIX/'private.json')['checks']
    check_result(data(f/'public.json'),data(FIX/'spec.json')['public'],h)
    check_result(data(root/'witness.json'),witnesses(a),h)
    p = data(root/'private.json')
    check_result(p,private,h)
    return any(type(r[2]) is int and r[2]==1 and x is False for r,x in zip(private,p['actual'])) and any(
        type(r[2]) is str and r[2] and x is False for r,x in zip(private,p['actual']))


def launch(j, root, green):
    ex = authority()
    if root==TASK:
        require(j.directory==STATE and green==green_pin(), 'live authorization')
    else:
        require(root.is_relative_to(R/'tmp') and j.directory.is_relative_to(R/'tmp'), 'test isolation')
    require(j.read() is None, 'existing task')
    task = uuid.uuid4().hex
    claim = reserve(root,task,ex)
    folder = root/'inputs'
    folder.mkdir()
    (folder/'candidate').mkdir()
    st = dict(task=task,claim=claim,authority=config()['exception'],label=LABEL,policy=PIN,
              source=digest(source()),green=green,candidate=[SHA,TREE],sessions=[],refs={},approved=[],
              counters=ex['legacy']['counters'],recoveries=ex['legacy']['recovered'],
              nonces={k:uuid.uuid4().hex for k in ('IMPLEMENTATION','AUDITOR')})
    peer.write(folder/'spec.json',safe(FIX/'spec.json').read_bytes())
    stage(folder,st,True,fixture.BAD)
    st['refs']=tree(root)
    record(j,st,'IMPLEMENTATION')
    for role,key in [('IMPLEMENTATION','implementation'),('AUDITOR','audit')]:
        verify_refs(root,st)
        require(st['pending']==role and len(st['sessions'])==int(role=='AUDITOR'),'phase')
        request_data,ctx = request(folder,st,role)
        result = peer.invoke(request_data,ctx,ex['prior_sessions']+st['sessions'],folder/(key+'.json'))
        verify_refs(root,st)
        st['sessions'].append(result['session'])
        st['refs']=tree(root)
        if role=='IMPLEMENTATION':
            transcript(folder,st,role,data(root/'claim.json')['start'],ex['prior_sessions'])
            record(j,st,'PUBLIC_TEST')
            stage(folder,st,False,result['result']['changes'])
            verify_refs(root,st)
            st['refs']=tree(root)
            record(j,st,'AUDITOR')
    record(j,st,'INTEGRITY')
    a = sessions(root,st,ex)
    report = independent(folder,st)
    validate_integrity(report,st)
    peer.write(root/'integrity.json',report)
    rules = data(folder/'implementation.json')['result']['changes']
    for name,rows in [('private',data(FIX/'private.json')['checks']),('witness',witnesses(a))]:
        peer.write(root/(name+'.json'),peer.test(folder/'candidate/validator.py',rules,rows))
    verify_refs(root,st)
    st['refs']=tree(root)
    record(j,st,'VERIFY_AUDIT')
    return st


def chain(j, root, st, ex, green):
    require(st and st['phase'] in PHASES[-2:], 'RECONCILE_ONLY')
    complete = st['phase']==PHASES[-1]
    verify_refs(root,st)
    require(st['refs']==tree(root) and st['authority']==config()['exception'] and
            st['candidate']==[SHA,TREE] and st['label']==LABEL and st['green']==green and
            canonical(st['counters'])==canonical(ex['legacy']['counters']) and
            canonical(st['recoveries'])==canonical(ex['legacy']['recovered']), 'checkpoint drift')
    files = sorted(j.directory.glob('*.record'))
    require(len(files)==5+int(complete),'missing phase')
    immutable = ('task','claim','authority','label','policy','source','candidate','counters',
                 'recoveries','nonces','green')
    previous = data(root/'claim.json')['start']
    for i,path in enumerate(files):
        row = data(path)['state']
        n = [0,1,1,2,2,2][i]
        require(all(canonical(row[k])==canonical(st[k]) for k in immutable) and
                row['phase']==PHASES[i] and row['pending']==(PHASES[i] if i<5 else None)
                and row['sessions']==st['sessions'][:n] and previous<=row['at']<=time.time()
                and row['next']==(['RECONCILE_ONLY']*4+['RESUME_VERIFY_ONLY','REVIEW_ONLY'])[i],
                'phase inconsistency')
        require(row['refs'].items() <= st['refs'].items() and (i==5 or row['approved']==[]),
                'premature or changed approval')
        if i==2:
            require(all('inputs/'+k in row['refs'] for k in
                        ('candidate/validator.py','freeze.json','public.json')), 'no pre-audit pin')
        if i==3:
            require(all('inputs/'+k in row['refs'] for k in anchor(st)['files']), 'no verifier pins')
        if i==4:
            require(row['refs']==st['refs'], 'unbound verification')
        if i in (0,2):
            key = 'implementation' if i==0 else 'audit'
            stats = data(root/'inputs'/(key+'.json'))['stats']
            require(row['at']<=stats['start'],'dispatch before reservation')
            previous=stats['end']
        else:
            previous=row['at']
    return complete


def resume(j, root, green):
    ex=authority()
    st=j.read()
    complete=chain(j,root,st,ex,green)
    a=sessions(root,st,ex)
    gate.classify(a)
    report=data(root/'integrity.json')
    validate_integrity(report,st)
    fresh=independent(root/'inputs',st)
    require(canonical(fresh)==canonical(report), 'different verification')
    boolean=proofs(root,st,a)
    paths={k.removeprefix('inputs/'):h for k,h in st['refs'].items()}
    paths['policy.json']=PIN
    checks=dict(SEMANTICS=a['verdict'] in ('PASS','PASS_WITH_LIMITATIONS') and not a['findings'],
                IDENTITY=a['implementation_session']==st['sessions'][0],
                INDEPENDENCE=st['sessions'][0]!=st['sessions'][1],
                EVIDENCE=report['files']==tree(root/'inputs'),
                CANDIDATE=report['candidate']==paths['candidate/validator.py'],
                SNAPSHOT=report['snapshot']==paths['freeze.json'], POLICY=report['policy']==PIN,
                SCHEMA=a['schema_version']=='auto02.audit.v2', BOOLEAN=boolean,
                HIDDEN=data(root/'private.json')['stats']['exit']==0)
    decision=gate.decide(a,checks,paths)
    verify_refs(root,st)
    require(tree(root)==st['refs'] and canonical(j.read())==canonical(st),'changed during decision')
    approval=dict(task=st['task'],snapshot=report['snapshot'],audit=paths['audit.json'],
                  integrity=paths['integrity.json'],scope=LABEL)
    if complete:
        require(canonical(st['approved'])==canonical([approval]) and
                canonical(st['decision'])==canonical(decision), 'changed approval')
        return st
    st.update(decision=decision,approved=[approval])
    record(j,st,PHASES[-1])
    return st


def green_pin():
    from xml.etree import ElementTree
    import actions
    p=R/'proof/green.json'
    g=data(p)
    require(g['source']==digest(source()) and g['policy']==PIN,'regression snapshot')
    for name,n in [('regression01',118),('self-test',82),('r1-final',32)]:
        xml=R/'proof'/(name+'.xml')
        require(sha(safe(xml))==g[name]['sha256'] and g[name]['exit']==0,'test evidence pin')
        doc=ElementTree.parse(xml).getroot()
        ids={x.get('name') for x in doc.iter('testcase')}
        require(len(list(doc.iter('testcase')))==n and not any(list(doc.iter(k))
                for k in ('failure','skipped','error')), 'incomplete regression')
        if name!='r1-final':
            require(actions.identity_ok(name,doc),'test identities')
        else:
            require(ids=={f'test_R1_{i:02d}' for i in range(1,33)},'R1 identities')
    return sha(p)


def dispatch(command):
    require(command in config()['allowed'],'unauthorized command')
    j=Journal(STATE)
    with rm.exclusive(STATE):
        if command=='status':
            return j.read() or dict(phase='UNUSED',approved=[],sessions=[])
        peer.clock(time.time())
        verify()
        green=green_pin()
        if command=='start':
            return launch(j,TASK,green)
        require(command=='resume','unknown operation')
        return resume(j,TASK,green)


if __name__=='__main__':
    try:
        require(len(sys.argv)==2,'exactly one action')
        st=dispatch(sys.argv[1])
        print(canonical({k:st.get(k) for k in ('task','phase','pending','sessions','approved',
                                               'decision','next','source')}).decode())
    except Exception as err:
        msg=str(err) if isinstance(err,Blocked) else type(err).__name__
        print('BLOCKED',msg,'RECONCILE_ONLY')
        sys.exit(2)
