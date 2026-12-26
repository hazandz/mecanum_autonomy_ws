"""Independent stdlib verifier. No imports from the controller or from the audited files."""
import hashlib
import json
from pathlib import Path
import sys


def check(condition):
    if not condition:
        raise ValueError('integrity mismatch')


def hashed(path):
    check(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def unique(items):
    check(len(items) == len(dict(items)))
    return dict(items)


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def strict(value, schema):
    kind = schema['type']
    check(type(value) is dict(object=dict, string=str, boolean=bool, integer=int, array=list)[kind])
    if kind == 'object':
        check(value.keys() == set(schema['required']) == schema['properties'].keys())
        for key, item in value.items():
            strict(item, schema['properties'][key])
    elif kind == 'array':
        check(len(value) <= 24)
        for item in value:
            strict(item, schema['items'])
    elif kind == 'string':
        check(0 < len(value) <= 800 and ('enum' not in schema or value in schema['enum']))


def verify(folder, source, anchor):
    names = {'initial.py','initial.public','initial.freeze','candidate/validator.py',
             'public.json','freeze.json','spec.json'}
    names.update(role+'.'+suffix for role in ('audit','implementation')
                 for suffix in ('input','events','json'))
    entries = list(folder.rglob('*'))
    check(not any(p.is_symlink() for p in entries))
    check({str(p.relative_to(folder)) for p in entries} == names | {'candidate'})
    observed = {name:hashed(folder/name) for name in names}
    check(observed == anchor['files'])
    for name in ('policy.json','audit.json','integrity.py'):
        check(hashed(source/name) == anchor['source'][name])
    policy = hashed(source/'policy.json')
    check(policy == anchor['policy'] and load(source/'policy.json')['runtime'] is False)
    check(observed['spec.json'] == anchor['spec'])
    freeze = load(folder/'freeze.json')
    task = anchor['task']
    candidate = observed['candidate/validator.py']
    snapshot = observed['freeze.json']
    check(candidate == anchor['candidate'] and snapshot == anchor['snapshot'])
    check(freeze['task'] == task and freeze['policy'] == policy and freeze['candidate'] == candidate)
    check(freeze['public'] == observed['public.json'] and freeze['spec'] == anchor['spec'])
    check(freeze['origin'] == anchor['sessions'][0] and freeze['source'] == anchor['supervisor'])
    check(freeze['inventory'] == {'validator.py':candidate})
    public = load(folder/'public.json')
    check(public['sha'] == candidate and public['task'] == task)
    request, receipt, events = [load(folder/('audit.'+ext)) for ext in ('input','json','events')]
    expected = dict(task=task, candidate=candidate, snapshot=snapshot, policy=policy,
                    nonce=anchor['nonce'], role='AUDITOR', implementation_session=freeze['origin'],
                    evidence=observed['public.json'])
    check(expected == request['binding'] == receipt['binding'] == events['binding'])
    check(events['prompt_sha256'] == receipt['prompt_sha256'] == observed['audit.input'])
    ctx = request['context']
    check(ctx['source'].encode() == (folder/'candidate/validator.py').read_bytes())
    check(ctx['freeze'] == freeze and ctx['spec'] == load(folder/'spec.json') and ctx['public_test']==public)
    messages = [e['item']['text'] for e in events['stream'] if e.get('item',{}).get('type')=='agent_message']
    check(len(messages)==1 and receipt['session']==anchor['sessions'][1])
    result = receipt['result']
    strict(result, load(source/'audit.json'))
    check(all(result[k] == v for k,v in expected.items()))
    check(json.dumps(json.loads(messages[0], object_pairs_hook=unique),sort_keys=True)
          == json.dumps(result,sort_keys=True))
    return dict(version='r1.integrity.1', task=task, candidate=candidate, snapshot=snapshot,
                policy=policy, files=observed, audit_session=receipt['session'], verified=True)


if __name__ == '__main__':
    print(json.dumps(verify(Path('/input'), Path('/source'), json.load(sys.stdin,object_pairs_hook=unique)),
                     sort_keys=True))
