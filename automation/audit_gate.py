import time
from policy import ROOT, POLICY, SHA, LABEL, require, parse, safe, canonical

IMPL = 'IMPLEMENTATION_AGENT'
AUDIT = 'AUDIT_AGENT'
VERDICTS = {'PASS','PASS_WITH_LIMITATIONS','REVISE','BLOCKED','INSUFFICIENT_EVIDENCE','FAIL'}


def request(role, task, snapshot, nonce, refs):
    require(role in (IMPL,AUDIT) and task and nonce and snapshot and refs, 'request scope')
    return dict(role=role, task=task, snapshot=snapshot, candidate=SHA, nonce=nonce,
                policy=POLICY, scope=LABEL, evidence=refs,
                next='MOCK_VERIFY' if role==AUDIT else 'OFFLINE_TEST')


def validate(result, expected, start, end):
    schema = parse(safe(ROOT/'schemas/result.json').read_bytes())
    require(type(result) is dict and set(result)==set(schema['required']), 'schema')
    for key, spec in schema['properties'].items():
        val = result[key]
        require(type(val) is {'array':list,'string':str,'integer':int}[spec['type']], 'field type')
        if type(val) is list:
            require(all(type(x) is str and x.strip() for x in val),'bad refs')
    require(all(canonical(result[k])==canonical(v) for k,v in expected.items())
            and result['evidence'] and result['verdict'] in VERDICTS, 'wrong binding')
    require(int(start)<=result['timestamp']<=int(end) and 0<=end-start<=120, 'stale result')
    return result


def advance(result):
    # AUTO-01 has no rule authorizing limited results to advance.
    require(result['verdict']=='PASS' and not result['findings'] and not result['limitations'],
            'audit did not clear next action')
    require(result['role']!=AUDIT or result['counterexamples'], 'no counterexample')


def independent(implementation, auditor):
    require(implementation['role']==IMPL and auditor['role']==AUDIT and
            implementation['nonce']!=auditor['nonce'] and
            implementation['task']==auditor['task'] and
            implementation['snapshot']==auditor['snapshot'], 'cross-role replay')


def native(a, frozen_at):
    """Validate structure; identity is trusted only via an externally authenticated digest."""
    keys = {'role','task','scope','snapshot','candidate','policy','auditor','timestamp',
            'evidence','verdict','findings','counterexamples','limitations','next'}
    require(type(a) is dict and set(a)==keys and a['role']==AUDIT and
            a['auditor']=='/root/auditor' and a['task']==a['scope']=='AUTO-01' and
            a['candidate']==SHA and a['policy']==POLICY and a['next']=='WORKSPACE_REVIEW'
            and type(a['timestamp']) is int and frozen_at<=a['timestamp']<=int(time.time())
            and type(a['verdict']) is str and a['verdict'] in VERDICTS, 'untrusted native identity')
    for key in ('counterexamples','limitations'):
        require(type(a[key]) is list and all(type(v) is str and v.strip() for v in a[key]),
                'native list type')
    require(a['counterexamples'] and type(a['findings']) is list and type(a['evidence']) is dict
            and len(a['evidence'])==3,'native evidence structure')
    for f in a['findings']:
        require(type(f) is dict and f['severity'] in
                ('BLOCKER','MAJOR','MINOR','IMPROVEMENT','OUT_OF_SCOPE') and
                all(type(f.get(k)) is str and f[k].strip() for k in
                    ('location','contract','reproduction','impact','expected','fix','root')),
                'native finding incomplete')
    require(a['verdict']!='PASS' or not (a['findings'] or a['limitations']), 'unclean PASS')
