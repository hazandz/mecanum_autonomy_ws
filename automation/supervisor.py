#!/usr/bin/python3
"""AUTO-01. No production runner or model-controlled commands."""
import sys
sys.dont_write_bytecode = True
import argparse
import json
import subprocess
import time
import uuid


import audit_gate as gate
import codex_adapter as agent
import evidence_index as evidence
import resource_monitor as monitor
import runner_adapter as runner
from checkpoint import Journal, limits, reconcile
from policy import (ROOT, LABEL, SHA, TREE, POLICY, CAM_HASH, source, git_identity, digest,
                    parse, policy, require, safe, sha, Blocked)

STEPS = ('INITIALIZED','PREFLIGHT','PLANNING','IMPLEMENTATION','OFFLINE_TEST','FREEZE',
         'AUDIT','RUNTIME_READY','RUNNING','VERIFY','CHECKPOINT','COMPLETED')
STATE = ROOT/'state'
PEAK = {str(ROOT):64<<20}


def pins():
    policy('SUPERVISOR','preflight')
    git_identity()
    return dict(candidate=SHA,tree=TREE,supervisor=digest(source()),version='AUTO-01/1',
                policy=POLICY,policy_version=1,authority='OWNER-AUTO-01-V1.0',
                binding=evidence.BINDING,campaign=CAM_HASH,tests=evidence.verify())


def initial(identity, previous=None):
    now = time.time()
    return dict(task=uuid.uuid4().hex,campaign=LABEL,phase='INITIALIZED',next='PREFLIGHT',
                pins=identity,resources=monitor.sample([ROOT]),progress=now,history=[['INITIALIZED',now]],blocker_since=None,
                recoveries=0,counters=(Journal(STATE/'control').read() or {}).get('counters',{}),hypothesis=None,
                evidence=[evidence.index(evidence.FILE,'AUTO-01','PROTECTED_ACTIVE','colcon')],
                pending=None,failure=None,cleanup='CLEAR',last_audit=None,implementation=None,
                simulation=None,peak_used_delta=0)


def refs(s, role):
    refs = [evidence.BINDING,*sorted(map(sha,s['pins']['tests']))]
    if role==gate.AUDIT:
        refs.append(digest(s['implementation']))
    return refs


def verify_peer(s, role):
    a = s['implementation' if role==gate.IMPL else 'last_audit']
    expected = gate.request(role,s['task'],s['pins']['supervisor'],a['session'],refs(s,role))
    i=STEPS.index('IMPLEMENTATION' if role==gate.IMPL else 'AUDIT')
    require(type(a['start']) in (int,float) and type(a['end']) in (int,float) and
            s['history'][i-1][1]<=a['start']<=a['end']<=s['history'][i][1]
            and a['observed']=='bwrap EROFS mock only' and a['requested']=='read-only'
            and a['cwd']=='/fixture' and a['cli_plan']==agent.plan(role)
            and a['task']==s['task'] and a['snapshot']==s['pins']['supervisor']
            and a['policy']==POLICY and type(a['session']) is str and len(a['session'])==32,
            'peer order or sandbox mismatch')
    require(a['transport']=='MOCK' and a['role']==role and a['exit']==0 and
            a['prompt_hash']==digest(expected), 'invalid peer provenance')
    gate.advance(gate.validate(a['result'],expected,a['start'],a['end']))


def check(s, identity, fresh=True):
    reconcile(s,identity)
    require(s['campaign']==LABEL and s['phase'] in STEPS, 'non-mock or illegal phase')
    i = STEPS.index(s['phase'])
    history=s.get('history')
    require(type(history) is list and [phase for phase,t in history]==list(STEPS[:i+1])
            and history[-1][1]==s['progress'] and s['progress']<=time.time()
            and all(type(t) in (int,float) and t>0 for _,t in history)
            and all(a[1]<=b[1] for a,b in zip(history,history[1:])), 'missing predecessor or clock drift')
    for key,phase in [('implementation','IMPLEMENTATION'),('last_audit','AUDIT'),('simulation','RUNNING')]:
        require((s[key] is not None)==(i>=STEPS.index(phase)), 'unexpected phase evidence')
    require(s['next']==(STEPS[i+1] if i+1<len(STEPS) else 'REVIEW_ONLY'),'phase jump')
    require(all(type(x) is int and 0<=x<=2 for x in s['counters'].values()),'counter drift')
    require(len(s['evidence'])==1 and s['evidence'][0]['path']==str(evidence.FILE)
            and s['evidence'][0]['sha256']==evidence.BINDING, 'missing evidence')
    if i>=STEPS.index('IMPLEMENTATION'):
        verify_peer(s,gate.IMPL)
    if i>=STEPS.index('FREEZE'):
        require(s['frozen']==identity['supervisor'],'source after freeze')
    if i>=STEPS.index('AUDIT'):
        verify_peer(s,gate.AUDIT)
        gate.independent(s['implementation']['result'],s['last_audit']['result'])
    if i>=STEPS.index('RUNNING'):
        require(s['simulation']==runner.replay_digest(s['task'],s['issued']),
                'simulated evidence drift')
    if fresh and s['phase']!='COMPLETED':
        limits(s,time.time())


def transition(j,s):
    check(s,pins())
    action = s['next']
    require(action in STEPS, 'no further transitions')
    now = monitor.sample([ROOT])
    monitor.budget(now,s['resources']['devices'],PEAK)
    s['peak_used_delta'] = max(s['peak_used_delta'],s['resources']['available']-now['available'])
    s['latest_resources'] = now
    s['pending'] = action
    j.save(s)
    try:
        if action in ('IMPLEMENTATION','AUDIT'):
            role = gate.IMPL if action=='IMPLEMENTATION' else gate.AUDIT
            res = agent.invoke(role,s['task'],s['pins']['supervisor'],refs(s,role))
            s['implementation' if role==gate.IMPL else 'last_audit'] = res
        elif action=='OFFLINE_TEST':
            require(evidence.verify()==s['pins']['tests'],'offline regression')
        elif action=='FREEZE':
            s['frozen'] = digest(source())
        elif action=='RUNNING':
            s['issued'] = int(time.time())
            s['simulation'] = runner.simulate(s['task'],s['pins']['tests'],s['issued'])
        i = STEPS.index(action)
        s.update(phase=action,progress=time.time(),pending=None,
                 next=STEPS[i+1] if i+1<len(STEPS) else 'REVIEW_ONLY')
        s['history'].append([action,s['progress']])
        check(s,pins())
    except BaseException as e:
        s.update(phase='BLOCKED' if isinstance(e,Blocked) else 'FAILED',
                 pending=action,failure=type(e).__name__,next='RECONCILE')
        j.save(s)
        raise
    j.save(s)


def operate(j, start, pause=False):
    s = j.read()
    identity = pins()
    controls = Journal(STATE/'control').read()
    require(not controls or controls['phase']=='FREEZE','corrective pending or exhausted')
    if start:
        if s:
            require(s['phase']=='COMPLETED' and s['pending'] is None, 'unfinished task: resume only')
        s = initial(identity,s)
        j.save(s)
    check(s,identity)
    while s['phase']!='COMPLETED':
        transition(j,s)
        if pause and s['phase']=='FREEZE':
            break
    return s


def review(pin):
    require(pin and len(pin)==64 and set(pin)<=set('0123456789abcdef'), 'external audit digest required')
    p = safe(ROOT/'audit'/(pin+'.json'))
    require(sha(p)==pin,'audit drift')
    a = parse(p.read_bytes())
    identity = pins()
    gate.native(a,0)
    require(a['snapshot']==identity['supervisor'] and a['policy']==POLICY and
            a['candidate']==SHA and a['role']==gate.AUDIT and a['scope']=='AUTO-01' and
            a['task']=='AUTO-01' and a['verdict'] in gate.VERDICTS and a['counterexamples'] and
            a['evidence'] and a['timestamp'] and a['next']=='WORKSPACE_REVIEW'
            and a['auditor'] and isinstance(a['limitations'],list) and
            isinstance(a['findings'],list),'native verdict mismatch')
    for path,h in a['evidence'].items():
        require(sha(safe(ROOT/path,(ROOT/'evidence',)))==h,'native evidence drift')
    require(a['evidence'].get('evidence/binding.json')==evidence.BINDING,'binding omitted')
    suites=[ROOT/k for k in a['evidence'] if k.startswith('evidence/reg') and k.endswith('.xml')]
    manifests=[ROOT/k for k in a['evidence'] if k.startswith('evidence/snapshot') and k.endswith('.json')]
    require(len(suites)==len(manifests)==1 and evidence.junit(suites[0])>0,'test evidence missing')
    frozen=parse(manifests[0].read_bytes())
    gate.native(a,frozen['frozen_at'])
    require(frozen['source']==source() and frozen['snapshot']==identity['supervisor'] and
            frozen['identity']==identity,'snapshot mismatch')
    for k,h in frozen['evidence'].items():
        require(sha(safe(ROOT/k,(ROOT/'evidence',)))==h,'frozen evidence mismatch')
    require(frozen['evidence'].get(str(suites[0].relative_to(ROOT)))==sha(suites[0]),'test not frozen')
    if a['verdict']=='PASS':
        require(not a['findings'] and not a['limitations'],'unclean PASS')
    return dict(trust='Only with digest from independent handoff; no execution authority',
                native_verdict=a['verdict'],limitations=a['limitations'],findings=a['findings'],
                snapshot=a['snapshot'],next='WORKSPACE_REVIEW',runtime=False)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('command')
    parser.add_argument('--pause-at-freeze',action='store_true')
    parser.add_argument('--sha256')
    args=parser.parse_args()
    cmd=args.command
    policy('SUPERVISOR',cmd)
    if cmd=='audit-status':
        if not args.sha256:
            return dict(status='UNVERIFIED',next='supply external --sha256 to verify',runtime=False)
        return review(args.sha256)
    if cmd=='preflight':
        identity=pins()
        now=monitor.sample([ROOT])
        monitor.budget(now,now['devices'],PEAK)
        return dict(identity=identity,resources=now,offline=True,runtime=False,next='dry-run')
    if cmd=='self-test':
        with monitor.exclusive(safe(STATE)):
            now=monitor.sample([ROOT])
            monitor.budget(now,now['devices'],PEAK)
            env=dict(agent.CLEAN,TMPDIR=str(safe(ROOT/'tmp')),PYTHONPATH=str(ROOT),
                     PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
            code=subprocess.run(['/usr/bin/python3','-Bs','-m','pytest','-q','-p','no:cacheprovider',
                                 '--noconftest','tests/test_auto.py'],cwd=ROOT,env=env,
                                timeout=180,stdout=sys.stderr).returncode
            require(code==0,'self-test failed or none collected')
            return dict(self_test='OFFLINE_OK',next='preflight')
    j=Journal(STATE)
    if cmd in ('status','report'):
        s=j.read()
        if s is None:
            return dict(phase='EMPTY',next='preflight')
        check(s,pins(),False)
        if cmd=='report':
            return s
    else:
        with monitor.exclusive(STATE):
            s=operate(j,cmd=='dry-run',args.pause_at_freeze)
    return dict(label=LABEL,task=s['task'],phase=s['phase'],next=s['next'],
                corrective=s['counters'],runtime_acceptance=None)


if __name__=='__main__':
    try:
        print(json.dumps(main(),indent=2))
    except Exception as exc:
        print(json.dumps(dict(status='BLOCKED', reason=str(exc) if isinstance(exc,Blocked)
                              else type(exc).__name__,next='RECONCILE_ONLY')))
        sys.exit(2)
