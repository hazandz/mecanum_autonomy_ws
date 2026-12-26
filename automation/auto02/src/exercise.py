"""Separate, one-shot intentional fault demonstration. Never approves the primary task."""
from workflow import *
J=S/'exercise'
PRIMARY_TIP='04aff8b32789ddd1503cfd378aa0a115b7f526692eff683b56d69fb7726eabef'


def primary():
    verify()
    j=Journal()
    require(sha(j.tip)==PRIMARY_TIP,'primary drift')
    s=j.read()
    d=directory(s)
    require(s['source']==live_pin() and s['pending']=='VERIFY_AUDIT' and s['policy']==P,'different task')
    for name,h in s['refs'].items():require(sha(safe(d/name,(d,)))==h,'primary evidence drift')
    impl=data(d/'main2.peer.json')
    audit=data(d/'primary0-audit.peer.json')
    require(impl['session']!=audit['session'] and s['sessions']==[impl['session'],audit['session']]
            and audit['binding']['implementation_session']==impl['session'],'primary identities')
    for peer,key in [(impl,'main2'),(audit,'primary0-audit')]:
        raw=data(d/(key+'.peer.events'))
        stream=raw.pop('stream')
        require(all(peer[k]==v for k,v in raw.items()),'metadata drift')
        decoded=live.decode(b'\n'.join(map(canonical,stream)),raw['stats'],peer['binding'],[])
        require(all(peer[k]==v for k,v in decoded.items()),'substitution')
    require(audit['result']['verdict']=='PASS' and not audit['result']['findings'] and
            audit['result']['candidate']==sha(d/s['path']) and
            audit['result']['snapshot']==sha(d/s['freeze']) and
            audit['result']['evidence']==sha(d/'main.public.json'),'binding')
    return s


def challenge():
    st=primary()
    require(not J.exists(),'one challenge only')
    j=Journal(J) if J.exists() else None
    clock(st['progress'])
    d=directory(st)
    proof=f.test(d/st['path'],st['rules'],data(Z/'fixture/private.json')['checks'])
    require(proof['stats']['exit']==0,'validator not solved')
    task=uuid.uuid4().hex
    write(E/'exercise-dispatch.json',dict(label=policy()['label'],task=task,
          trigger='OWNER SECTION 14 intentional fault',parent=st['task'],independent_check=proof,
          primary_status='RECONCILE_ONLY',prior_tip=PRIMARY_TIP))
    J.mkdir()
    j=Journal(J)
    (E/task).mkdir()
    s=dict(task=task,scope=policy()['scope'],policy=P,source=live_pin(),candidate=[SHA,TREE],
           phase='READY',next='INJECTION',pending=None,progress=time.time(),resources=resources(),
           counters=st['counters'],sessions=[],approved=[],refs={},recoveries=st['recoveries'])
    j.save(s)
    return inject(j,s,'CONTROLLER_INJECTED_FAULT')


if __name__=='__main__':
    with rm.exclusive(S):
        print(challenge()['phase'])
