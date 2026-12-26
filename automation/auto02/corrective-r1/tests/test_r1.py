"""Offline R1 regressions. Fake only peer transport. Never use controller dispatch for live commands."""
import copy, json, shutil, tempfile, time, uuid
from unittest.mock import patch
from pathlib import Path
import pytest
import r1 as c
import gate, peer, integrity, fixture
from base import data, canonical, digest, Blocked, sha, E, BOOT

DENY=(Blocked,TypeError,ValueError,KeyError,OSError)
MIXED="Boolean witness supplied. Snapshot digest and audit identity remain unverified."


def limit(code):
    return dict(limitation_id='L'+code,code=code,status='OPEN',scope=gate.config()['scopes'][code],
                evidence_refs=['binding'])


def semantic():
    return dict(verdict='PASS',schema_version='auto02.audit.v2',checks=['case multiplicity'],
                witnesses=[dict(cases=list('ACB'),candidate='demo2',complete=True,expected=True),
                           dict(cases=list('ABCA'),candidate='demo2',complete=True,expected=False)],
                limitations=[],findings=[])


def mock_transport(binding,ctx,known,path):
    assert path.is_relative_to(c.R/'tmp')
    sid=str(uuid.uuid4())
    role=binding['role']
    a=dict(binding)
    if role=='AUDITOR':
        a.update(semantic())
        a.update(verdict='PASS_WITH_LIMITATIONS',
                 limitations=[limit(k) for k in ('BOOLEAN','SNAPSHOT','IDENTITY','ISOLATION')])
    else:
        a.update(file='validator.py',changes=dict(case_rule='exact_multiset',
                 candidate_rule='pinned',status_rule='strict_true'))
    raw=b'\n'.join(map(canonical,[dict(type='thread.started',thread_id=sid),dict(type='turn.started'),
            dict(type='item.completed',item=dict(type='agent_message',text=canonical(a).decode())),
            dict(type='turn.completed')]))
    now=time.time()
    stats=dict(start=now,end=now,exit=0,identity=[9901 if role=='AUDITOR' else 9900,1,BOOT])
    with patch.object(peer,'_transmit',return_value=(stats,raw,b'')):
        return original(binding,ctx,known,path)


original=peer.invoke


@pytest.fixture(scope='module')
def seed():
    with tempfile.TemporaryDirectory(dir=c.R/'tmp') as t:
        path=Path(t)
        (path/'j').mkdir()
        (path/'task').mkdir()
        j=c.Journal(path/'j')
        with patch.object(peer,'invoke',side_effect=mock_transport) as invoke:
            st=c.launch(j,path/'task','MOCK_ONLY')
            assert len(st['sessions'])==invoke.call_count==2 and st['approved']==[]
        yield path


@pytest.fixture
def work(seed):
    with tempfile.TemporaryDirectory(dir=c.R/'tmp') as t:
        p=Path(t)
        shutil.copytree(seed,p,dirs_exist_ok=True)
        yield c.Journal(p/'j'),p/'task'


def resume(work):
    with patch.object(peer,'invoke',side_effect=AssertionError('duplicate dispatch')):
        return c.resume(*work,'MOCK_ONLY')


def auditor(work):
    return data(work[1]/'inputs/audit.json')['result']


def decision(a,**changes):
    refs={p:'mock-ref' for _,p in gate.SOURCES.values()}
    return gate.decide(a,dict(dict.fromkeys(gate.SOURCES,True),**changes),refs)


def test_R1_01(work):
    a=auditor(work)
    a.update(semantic())
    d=decision(a)
    assert d['maximum_scope']==c.LABEL and d['runtime'] is False and d['decision']=='COMPLETED_SYNTHETIC'


def test_R1_02(work):
    for bad in (False,1,'true',None):
        with pytest.raises(Blocked):decision(auditor(work),SNAPSHOT=bad)


def test_R1_03(work):
    with pytest.raises(Blocked):decision(auditor(work),IDENTITY=False)


def test_R1_04(work):
    a=auditor(work)
    for key in ('BOOLEAN','SNAPSHOT','IDENTITY','EVIDENCE','CANDIDATE','POLICY','SCHEMA','INDEPENDENCE'):
        with pytest.raises(Blocked):decision(a,**{key:False})
    a['limitations']=[MIXED]
    with pytest.raises(Blocked):decision(a)


def test_R1_05(work):
    a=auditor(work)
    for code in ['UNKNOWN','invented']:
        a['limitations'][0]['code']=code
        with pytest.raises(Blocked):decision(a)


def test_R1_06(work):
    for key in limit('BOOLEAN'):
        a=auditor(work)
        del a['limitations'][0][key]
        with pytest.raises(Blocked):decision(a)
    for bad in (None,1,{},[1]):
        a=auditor(work)
        a['limitations']=bad
        with pytest.raises(Blocked):decision(a)


def test_R1_07(work):
    a=auditor(work)
    a['limitations'][0]['limitation_id']=a['limitations'][1]['limitation_id']
    with pytest.raises(Blocked):decision(a)


def test_R1_08(work):
    a=auditor(work)
    a['limitations'].append(dict(a['limitations'][0],status='RESOLVED'))
    with pytest.raises(Blocked):decision(a)
    a['limitations']=a['limitations'][-1:]
    with pytest.raises(Blocked):decision(a)


def verify_fault(work,key,value):
    j,root=work
    expected=c.anchor(j.read())
    expected[key]=value
    with pytest.raises(ValueError):integrity.verify(root/'inputs',gate.SRC,expected)


def test_R1_09(work):
    h=c.anchor(work[0].read())['candidate']
    verify_fault(work,'candidate',f'{int(h[:2],16)^1:02x}'+h[2:])


def test_R1_10(work):
    j,root=work
    (root/'inputs/candidate/validator.py').write_bytes(fixture.render(fixture.FAULT))
    with pytest.raises(Blocked):resume(work)
    with pytest.raises(ValueError):integrity.verify(root/'inputs',gate.SRC,c.anchor(j.read()))


def test_R1_11(work):
    j,root=work
    peer_result=auditor(work)
    peer_result.update(candidate='f'*64,observed='f'*64)
    with pytest.raises(Blocked):decision(peer_result)
    assert c.anchor(j.read())['candidate']!=peer_result['candidate']


def test_R1_12(work):
    verify_fault(work,'snapshot','1'*64)


def test_R1_13(work):
    verify_fault(work,'policy','0'*64)


def test_R1_14(work):
    verify_fault(work,'task',uuid.uuid4().hex)


def test_R1_15(work):
    j,root=work
    st=j.read()
    st['sessions'][1]=st['sessions'][0]
    with pytest.raises(Blocked):c.sessions(root,st,c.authority())


def test_R1_16(work):
    j,root=work
    st=j.read()
    transcript=data(root/'inputs/audit.events')
    with pytest.raises(Blocked,match='replay'):
        peer.decode(b'\n'.join(map(canonical,transcript['stream'])),transcript['stats'],
                    transcript['binding'],st['sessions'])


def test_R1_17(work):
    a=auditor(work)
    a['verdict']='REVISE'
    with pytest.raises(Blocked):decision(a)


def test_R1_18(work):
    a=auditor(work)
    a.update(verdict='PASS',findings=[dict(severity='MAJOR',behavior='x',example=0,correction='y')])
    with pytest.raises(Blocked):decision(a)


def test_R1_19(work):
    with pytest.raises(Blocked):decision(auditor(work),HIDDEN=False)
    j,root=work
    p=data(root/'private.json')
    p['actual'][3]=True
    p['stdout']=json.dumps(p['actual'])
    (root/'private.json').write_bytes(canonical(p))
    with pytest.raises(Blocked):c.proofs(root,j.read(),auditor(work))


def test_R1_20(work):
    (work[1]/'integrity.json').unlink()
    with pytest.raises(DENY):resume(work)


def test_R1_21(work):
    j,root=work
    row=data(root/'integrity.json')
    for fault in [dict(verified=1),dict(verified=False),dict(version='unknown'),dict(denied=True)]:
        with pytest.raises(Blocked):c.validate_integrity(dict(row,**fault),j.read())


def test_R1_22(work):
    for row in (c.R/'proof/red.log').read_text().splitlines():
        if row.startswith('{'):
            a=auditor(work)
            a['limitations']=json.loads(row)['limitations']
            with pytest.raises(Blocked):decision(a)
    a=auditor(work)
    a['schema_version']='auto02.audit.v1'
    with pytest.raises(Blocked):decision(a)


def test_R1_23(work):
    j,root=work
    (root/'inputs/audit.events').unlink()
    with pytest.raises(DENY):resume(work)
    assert j.read()['approved']==[] and j.read()['pending']=='VERIFY_AUDIT'


def test_R1_24(work):
    result=resume(work)
    assert result['phase']=='COMPLETED_SYNTHETIC' and len(result['approved'])==1
    assert len(result['decision']['resolutions'])==10 and result['decision']['runtime'] is False


def test_R1_25(work):
    st=resume(work)
    before=c.tree(work[1].parent)
    assert st==resume(work) and c.tree(work[1].parent)==before


def test_R1_26(work):
    j,root=work
    with patch.object(gate,'decide',side_effect=InterruptedError):
        with pytest.raises(InterruptedError):resume(work)
    assert j.read()['approved']==[]
    with patch.object(c,'independent',wraps=c.independent) as verify:
        assert resume(work)['phase']=='COMPLETED_SYNTHETIC' and verify.call_count==1
    j.tip.write_bytes((j.directory/'000004.record').read_bytes())
    with pytest.raises(Blocked):resume(work)


def test_R1_27(work):
    ex=c.authority()
    assert ex['consumed']==1 and ex['additional_infrastructure_retries']==0
    s=work[0].read()
    assert s['counters']['audit-gate']==s['counters']['fixture-validator']==s['recoveries']==2
    assert ex['authorized_findings']==['F01','F02'] and s['authority']==gate.config()['exception']


def test_R1_28(work):
    before=c.tree(work[1])
    with pytest.raises(Blocked):c.reserve(work[1],uuid.uuid4().hex,c.authority())
    assert before==c.tree(work[1])
    with pytest.raises(Blocked,match='live reservation'):
        peer._transmit({'role':'IMPLEMENTATION'},work[1]/'implementation.json',[],b'')


def test_R1_29(work):
    assert resume(work)['decision']['runtime'] is False
    for action in ('prepare','launch','runtime','training'):
        with pytest.raises(Blocked):c.dispatch(action)


def test_R1_30(work):
    a=auditor(work)
    d=decision(a)
    assert d['remaining']==[limit('ISOLATION')] and d['original_verdict']=='PASS_WITH_LIMITATIONS'
    assert d['runtime'] is False and d['maximum_scope']==c.LABEL


def test_R1_31(work):
    j,root=work
    (root/'inputs/candidate/other.py').touch()
    with pytest.raises(ValueError):integrity.verify(root/'inputs',gate.SRC,c.anchor(j.read()))
    with pytest.raises(Blocked):resume(work)


def test_R1_32(work):
    j,root=work
    row=data(root/'integrity.json')
    row['task']=uuid.uuid4().hex
    with pytest.raises(Blocked):c.validate_integrity(row,j.read())
