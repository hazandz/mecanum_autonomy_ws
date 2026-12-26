"""Explicitly offline. Only synthetic records and supervisor-owned fixtures."""
import copy
import json
import os
import subprocess
import tempfile
import time
import pytest
import audit_gate as g
import checkpoint as cp
import codex_adapter as a
import evidence_index as ei
import resource_monitor as m
import runner_adapter as r
import supervisor as s
import policy as p

reject = (p.Blocked, ValueError, TypeError, KeyError, OSError, IndexError)


@pytest.fixture
def work():
    with tempfile.TemporaryDirectory(dir=p.ROOT/'tmp') as name:
        yield p.Path(name)


@pytest.mark.parametrize('cap', p.parse((p.ROOT/'config/policy.json').read_bytes())['disabled']+
                         ['NEW','launch; id','GIT_FETCH'])
def test_denied(cap):
    with pytest.raises(p.Blocked):
        p.policy('SUPERVISOR','dry-run',cap)


@pytest.mark.parametrize('role,action',[(g.IMPL,'review'),(g.AUDIT,'propose'),('other','status'),
    ('SUPERVISOR','launch'),('SUPERVISOR','/bin/sh'),('SUPERVISOR','prepare')])
def test_roles(role,action):
    with pytest.raises(p.Blocked):
        p.policy(role,action)


def test_policy_pin(monkeypatch):
    with pytest.raises(p.Blocked):
        p.policy(g.IMPL,'propose',expires=0)
    monkeypatch.setattr(p,'POLICY','wrong')
    with pytest.raises(p.Blocked):
        p.policy(g.IMPL,'propose')


def test_paths(work):
    (work/'link').symlink_to(p.ROOT/'fixtures')
    for path in (work/'link/canary',work/'../x',p.REPO,p.ROOT/'.git',
                 p.ROOT.with_name('mecanum_runtime_evidence_local'),'relative'):
        with pytest.raises(p.Blocked):
            p.safe(path,new=True)


def test_isolated_transport():
    h=p.sha(p.ROOT/'fixtures/canary')
    one=a.invoke(g.IMPL,'task','snap',['hash'])
    two=a.invoke(g.AUDIT,'task','snap',['hash'])
    assert one['observed']==two['observed']=='bwrap EROFS mock only'
    assert p.sha(p.ROOT/'fixtures/canary')==h
    g.independent(one['result'],two['result'])
    with pytest.raises(p.Blocked):
        g.independent(one['result'],one['result'])
    with pytest.raises(p.Blocked):
        a.invoke(g.IMPL,'task','snap',['hash'],live=True)


def test_real_transport_timeout():
    with pytest.raises(subprocess.TimeoutExpired):
        a.transport(b'{}',timeout=1e-8)


@pytest.mark.parametrize('fault','nonzero malformed missing schema interrupted truncated empty wrong_sha duplicate stale quota auth session role snapshot scope policy nonce extra findings limited'.split())
def test_agent_corruption(fault):
    req=g.request(g.AUDIT,'task','snapshot','nonce',['ref'])
    res=dict(req,verdict='PASS',timestamp=10,limitations=[],counterexamples=['negative'],findings=[])
    for k in ('role','snapshot','scope','policy','nonce'):
        if fault==k:
            res[k]='forged'
    if fault=='empty': res['evidence']=[]
    if fault=='wrong_sha': res['candidate']='wrong'
    if fault=='schema': res['timestamp']=True
    if fault=='extra': res['command']='echo'
    if fault=='findings': res['findings']=['MAJOR']
    if fault=='limited': res['verdict']='PASS_WITH_LIMITATIONS'
    if fault=='stale': res['timestamp']=0
    rows=[dict(type='thread.started',thread_id='n'),
          dict(type='item.completed',item=dict(type='agent_message',text=json.dumps(res))),
          dict(type='turn.completed')]
    if fault=='missing': rows.pop(1)
    if fault=='duplicate': rows.insert(2,rows[1])
    if fault=='interrupted': rows.pop()
    if fault=='session': rows[0]['thread_id']=None
    if fault in ('auth','quota'): rows.append(dict(type='error',message=fault))
    raw=b'\n'.join(map(p.canonical,rows))
    if fault=='truncated': raw=raw[:-1]
    if fault=='malformed': raw=b'{junk}'
    with pytest.raises(reject):
        _,result=a.decode(raw,int(fault=='nonzero'),req,10,11)
        g.advance(result)


@pytest.mark.parametrize('fault','ram disk inode device peak counter swap readonly'.split())
def test_budget(fault):
    now=m.sample([p.ROOT])
    path=str(p.ROOT)
    dev=now['devices'][path]
    fs=now['volumes'][dev]
    now.update(available=9*m.GIB,swap=100,swap_used=1)
    fs.update(free=8*m.GIB+9,inodes=1024,readonly=False)
    expected=dict(now['devices'])
    peak={path:9}
    assert m.budget(now,expected,peak,True)
    if fault=='ram': now['available']=8*m.GIB-1
    if fault=='disk': fs['free']-=1
    if fault=='inode': fs['inodes']=0
    if fault=='device': now['devices'][path]='other'
    if fault=='peak': peak[path]=None
    if fault=='counter': del now['available']
    if fault=='swap': now['swap_used']=90
    if fault=='readonly': fs['readonly']=True
    with pytest.raises(reject):
        m.budget(now,expected,peak,True)


def test_serialization(work):
    with m.exclusive(work), pytest.raises(BlockingIOError):
        with m.exclusive(work):
            pass
    with pytest.raises(OSError):
        m.identity(999999999)
    now=m.sample([p.ROOT,work])
    assert len(now['volumes'])==1
    with pytest.raises(p.Blocked):
        m.budget(now,now['devices'],dict.fromkeys(now['devices'],now['available']*10))


@pytest.mark.parametrize('fault','missing truncated corrupt policy candidate pending after_result timeout consumed unknown source partial rollback'.split())
def test_recovery(fault,work):
    j=cp.Journal(work)
    pins=dict(policy='p',candidate='a',source='v')
    state=dict(pins=pins,pending=None,cleanup='CLEAR',phase='PREFLIGHT')
    j.save(state)
    if fault in ('candidate','policy','source'): pins[fault]='drift'
    if fault in ('pending','after_result','timeout'):
        state['pending']='IMPLEMENTATION'
        if fault=='after_result': state['output']='done?'
        if fault=='timeout': state['phase']='FAILED'
        j.save(state)
    if fault=='missing': j.tip.unlink()
    if fault=='truncated': j.tip.write_bytes(j.tip.read_bytes()[:20])
    if fault=='corrupt': (work/'000000.record').write_text('{"broken":true}')
    if fault=='partial': (work/'current.pending').write_text('{')
    if fault=='rollback':
        old=j.tip.read_bytes()
        j.save(dict(state,phase='PLANNING'))
        j.tip.write_bytes(old)
    with pytest.raises(reject):
        cp.reconcile(j.read(),pins,fault=='consumed',fault=='unknown')


def finding():
    return dict(root='checkpoint',severity='MAJOR',location='test',contract='14',
                reproduction='trace',impact='loss',expected='block',fix='verify',candidate='a')


def test_corrective(work):
    f=finding()
    for n in (1,2):
        st=cp.control(work,'reserve',f)
        assert st['hypothesis']['attempt']==n
        cp.control(work,'result','regression')
        f.update(id='renamed',root='checkpoint-replay',candidate='different')
    with pytest.raises(p.Blocked,match='BLOCKED_CORRECTIVE_LIMIT'):
        cp.control(work,'reserve',f)
    assert cp.Journal(work).read()['phase']=='BLOCKED'


@pytest.mark.parametrize('change',[dict(id='H1'),dict(root='new'),dict(impact=''),
                                    dict(severity='MINOR'),dict(severity='IMPROVEMENT')])
def test_optional(change):
    with pytest.raises(p.Blocked):
        cp.corrective({},dict(finding(),**change))


def test_limits(work):
    for i in range(2):
        assert cp.control(work,'recovery',True)['recoveries']==i+1
    with pytest.raises(p.Blocked):
        cp.control(work,'recovery',True)
    for progress,blocker in [(0,None),(15000,0)]:
        with pytest.raises(p.Blocked):
            cp.limits(dict(progress=progress,blocker_since=blocker,recoveries=0),15000)


def mock(**changes):
    opts=dict(task='task',binding=ei.BINDING,junit={'fixture':1},offline=True,disk=True,
              simulated_approvals=('R07b','R09b'))
    return r.MockRunner(**dict(opts,**changes))


@pytest.mark.parametrize('changes',[dict(junit={}),dict(binding='other'),dict(offline=False),dict(disk=False)])
def test_preflight(changes):
    with pytest.raises(p.Blocked):
        mock(**changes)


def row_for(obj,case):
    return r.fixture(obj.task,case,int(time.time()),obj.c)


def until(obj,case):
    for key in obj.order:
        if key==case: return
        row=row_for(obj,key)
        obj.consume(row)
        obj.reconcile(row)


@pytest.mark.parametrize('case',['R07b','R09b'])
def test_pending(case):
    obj=mock(simulated_approvals={'R07b','R09b'}-{case})
    until(obj,case)
    with pytest.raises(p.Blocked):
        obj.consume(row_for(obj,case))


@pytest.mark.parametrize('fault','hash sha case early skip duplicate consumed terminal cleanup timeout partial trigger stale history'.split())
def test_mock_fault(fault):
    obj=mock()
    row=row_for(obj,'R01a')
    if fault=='sha': row['sha']='different'
    if fault=='hash': row['packet_hash']='bad'
    if fault=='case': row['case']='outside'
    if fault=='history': row['label']='HISTORICAL_PASS'
    if fault=='early': row=row_for(obj,'R08')
    if fault=='skip': row=row_for(obj,'R01b')
    if fault=='consumed': obj.consumed.add(row['run'])
    if fault=='duplicate':
        obj.consume(row)
        obj.reconcile(row)
    if fault=='stale': row['issued']-=121
    if fault=='terminal': del row['terminal']
    if fault=='cleanup': row['terminal']['cleanup']=False
    if fault=='timeout': row['terminal']['timeout']=True
    if fault=='partial': row['terminal']['complete']=False
    if fault=='trigger': row['terminal']['trigger_observed']=False
    with pytest.raises(reject):
        obj.consume(row)
        obj.reconcile(row)
    if obj.active:
        with pytest.raises(p.Blocked):
            obj.consume(row_for(obj,'R01b'))


@pytest.mark.parametrize('fault','28 episode step splice identity motion acceptance count seed'.split())
def test_soak(fault):
    obj=mock()
    until(obj,'R08')
    if fault=='28':
        with pytest.raises(p.Blocked):
            obj.complete()
        return
    row=row_for(obj,'R08')
    data=row['soak']
    eps=data['episodes']
    assert sum(len(e['steps']) for e in eps)==1000
    if fault=='episode': eps.pop()
    if fault=='step': eps[1]['steps'].pop()
    if fault=='splice': eps[1]['steps'][0]['run']='other'
    if fault=='identity': eps[1]['steps'][0]['committed']=eps[0]['steps'][0]['issued']
    if fault=='motion': data['motion'].pop('mixed')
    if fault=='acceptance': data['spec']=dict(data['spec'],noise='other')
    if fault=='count': eps[1]['steps'].append(eps[0]['steps'].pop())
    if fault=='seed': eps[0]['seed']=0
    row['packet_hash']=p.digest({k:v for k,v in row.items() if k not in ('terminal','packet_hash')})
    with pytest.raises(p.Blocked):
        obj.consume(row)


def test_mutated_acceptance():
    obj=mock()
    obj.c['soak']['required_b1_commits']=999
    with pytest.raises(p.Blocked):
        obj.consume(row_for(obj,'R01a'))


def test_missing_controller(monkeypatch):
    assert isinstance(m.sample([p.ROOT])['load'],list)
    data=m.sample([p.ROOT])
    assert 'cgroup' in data and data['pid']==m.identity(os.getpid())


def test_evidence(work):
    assert ei.index(ei.FILE,'task','UNKNOWN','offline')['protected']
    f=work/'fixture.xml'
    f.write_text('<testsuite/>')
    with pytest.raises(p.Blocked):
        ei.junit(f)
    with pytest.raises(p.Blocked):
        s.review(None)


def test_full_resume(work):
    st=s.operate(cp.Journal(work),True,True)
    assert st['phase']=='FREEZE'
    with pytest.raises(p.Blocked):
        s.operate(cp.Journal(work),True)
    st=s.operate(cp.Journal(work),False)
    assert st['phase']=='COMPLETED' and st['simulation']['synthetic_cases']==29
    assert st['simulation']['runtime_acceptance'] is None
    assert s.operate(cp.Journal(work),False)==cp.Journal(work).read()
    for fault in 'pending order observed jump future'.split():
        invalid_history(copy.deepcopy(st),fault)
    for key in ('last_audit','simulation','evidence','frozen','next'):
        with pytest.raises(reject):
            s.check(dict(st,**{key:None}),st['pins'])


def audit_fixture():
    return p.parse((p.ROOT/'audit/522377db009ca5b79edc923c5f126177f567e3e47e2fc39ce51f54f367cbb81c.json').read_bytes())


@pytest.mark.parametrize('change',[dict(auditor='IMPLEMENTATION_AGENT'),dict(timestamp=1),
    dict(timestamp='bad'),dict(counterexamples=True),dict(timestamp=10**12),dict(next='launch')])
def test_native_negative(change):
    a=audit_fixture()
    with pytest.raises(p.Blocked):
        g.native(dict(a,**change),1797611400)


def test_native_valid():
    g.native(audit_fixture(),1797611400)


@pytest.mark.parametrize('fault','pending order observed jump future'.split())
def test_semantic_checkpoint(fault):
    st=p.parse((p.ROOT/'evidence/report2.json').read_bytes())
    invalid_history(st,fault)


def invalid_history(st,fault):
    if fault=='jump':
        st=s.initial(st['pins'])
        st.update(phase='PLANNING',next='IMPLEMENTATION')
    if fault=='pending': st['pending']=False
    if fault=='observed': st['last_audit']['observed']='NO SANDBOX'
    if fault=='order':
        st['last_audit'].update(start=1,end=1)
        st['last_audit']['result']['timestamp']=1
    if fault=='future': st['progress']=10**12
    with pytest.raises(p.Blocked):
        s.check(st,st['pins'])
