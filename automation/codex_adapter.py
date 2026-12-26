"""CLI 0.179 plan and bounded mock transport. Live execution intentionally disabled."""
import os
import subprocess
import time
import uuid
from policy import ROOT, safe, require, policy, parse, canonical, digest, Blocked
from audit_gate import request, validate, IMPL, AUDIT

CLEAN = {'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/nonexistent'}


def plan(role):
    policy(role, {IMPL:'propose',AUDIT:'review'}.get(role))
    return ['/STATIC_AUDIT_HOME/.local/bin/codex','-a','never','exec','--json','--no-subagents',
            '--ignore-user-config','--ignore-rules','--ephemeral','--skip-git-repo-check',
            '-s','read-only','-C',str(ROOT/'fixtures'),'--output-schema',
            str(ROOT/'schemas/result.json'),'-']


def decode(raw, code, expected, start, end):
    require(code==0 and raw and len(raw)<=65536, 'CLI exit/error')
    events = [parse(line) for line in raw.splitlines()]
    for e in events:
        if e.get('type') in ('error','turn.failed'):
            msg = str(e).lower()
            raise Blocked('quota' if 'quota' in msg else 'auth' if 'auth' in msg else 'interrupted')
    require([e['type'] for e in events]==['thread.started','item.completed','turn.completed'],
            'interrupted or duplicate')
    item = events[1]['item']
    require(item['type']=='agent_message' and events[0]['thread_id'], 'missing final')
    return events[0]['thread_id'], validate(parse(item['text']),expected,start,end)


def transport(payload, timeout=10):
    require(0 < timeout <= 30, 'timeout bounds')
    cmd = ['/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session',
           '--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64',
           '--ro-bind',str(safe(ROOT/'fixtures')),'/fixture','--chdir','/fixture',
           '/usr/bin/python3','-IBS','agent.py']
    # Only the frozen mock executable. Timeout/cancel terminates this owned sandbox.
    with subprocess.Popen(cmd, stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,env=CLEAN,close_fds=True) as p:
        try:
            output,_ = p.communicate(payload,timeout=timeout)
        except BaseException:
            p.kill()
            p.wait()
            raise
        return output,p.returncode


def invoke(role, task, snapshot, refs, *, live=False):
    argv = plan(role)
    require(live is False, 'LIVE_CLI_INTEGRATION_NOT_VERIFIED')
    expected = request(role,task,snapshot,uuid.uuid4().hex,refs)
    start = time.time()
    raw,code = transport(canonical(expected))
    end = time.time()
    session,result = decode(raw,code,expected,start,end)
    require(session==expected['nonce'], 'unexpected mock peer')
    return dict(role=role,task=task,snapshot=snapshot,policy=result['policy'],session=session,
                prompt_hash=digest(expected),start=start,end=end,exit=code,result=result,
                cwd='/fixture',requested='read-only',observed='bwrap EROFS mock only',
                transport='MOCK',cli_plan=argv)
