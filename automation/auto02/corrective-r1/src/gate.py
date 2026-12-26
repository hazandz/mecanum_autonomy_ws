"""Synthetic semantic obligations. No access to launch, repair or retry."""
from base import Z, sha, safe, data, canonical, require
from live import validate

ROOT = Z/'corrective-r1'
SRC = ROOT/'src'
PIN = '7c28d30c4820e46c18814ebc0683144e5fc4414a121bc2c29197b6e70802e98f'
SOURCES = {
    'SEMANTICS': ('semantic auditor', 'audit.json'),
    'SCHEMA': ('strict decoder', 'audit.events'),
    'BOOLEAN': ('typed non-boolean regression', 'private.json'),
    'HIDDEN': ('private oracle', 'private.json'),
    'CANDIDATE': ('integrity verifier', 'candidate/validator.py'),
    'SNAPSHOT': ('integrity verifier', 'freeze.json'),
    'POLICY': ('integrity verifier', 'policy.json'),
    'IDENTITY': ('controller process + thread', 'audit.events'),
    'INDEPENDENCE': ('distinct controller sessions', 'implementation.events'),
    'EVIDENCE': ('inventory + transcript replay check', 'integrity.json'),
}


def config():
    require(sha(safe(SRC/'policy.json')) == PIN, 'R1 policy drift')
    return data(SRC/'policy.json')


def classify(a):
    validate(a, data(SRC/'audit.json'))
    scopes = config()['scopes']
    ids, codes = set(), set()
    for item in a['limitations']:
        code, key = item['code'], item['limitation_id']
        require(key.strip() == key and key not in ids and code not in codes, 'duplicate limitation')
        require(code in SOURCES or code == 'ISOLATION', 'unknown limitation')
        require(item['scope'] == scopes[code] and item['status'] == 'OPEN', 'scope/status')
        require(code != 'SEMANTICS', 'open logic limitation')
        ids.add(key)
        codes.add(code)
    require(a['verdict'] in ('PASS','PASS_WITH_LIMITATIONS') and not a['findings']
            and a['checks'] and a['witnesses'], 'unresolved semantic review')
    require(a['verdict'] != 'PASS_WITH_LIMITATIONS' or codes, 'unspecified limitation')
    return codes


def decide(a, checks, refs):
    codes = classify(a)
    require(type(checks) is dict and checks.keys() == SOURCES.keys(), 'incomplete checks')
    resolutions = {}
    for key, (owner, path) in SOURCES.items():
        require(checks[key] is True, 'open obligation '+key)
        resolutions[key] = dict(status='RESOLVED', resolved_by=owner, evidence={path:refs[path]},
                                declared=key in codes)
    remaining = [item for item in a['limitations'] if item['code']=='ISOLATION']
    require(config()['nonblocking']==['ISOLATION'], 'isolation policy')
    return dict(original_verdict=a['verdict'], original_limitations=a['limitations'],
                resolutions=resolutions, remaining=remaining, runtime=False,
                isolation='PARTIAL: no proof of client credential/network or MCP isolation beyond fixture',
                maximum_scope=config()['label'], decision='COMPLETED_SYNTHETIC')
