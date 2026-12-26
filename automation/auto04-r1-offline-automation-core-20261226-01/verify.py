"""So sánh trong tiến trình chỉ đọc, tách khỏi tính kết quả."""
import json
from sandbox import D


def compare(number,revision):
    def get(path):
        return json.loads((D/path).read_bytes())
    raw = get('results/'+number+'.json')
    status = get('results/'+number+'.exit')
    expected = get('criteria/expected.json')
    inventory = get('criteria/checks.json')
    required = get('criteria/controls.json')['tests']
    errors = []
    if status != 0 or not raw['ok'] or raw['revision']!=revision:
        errors.append(['exit',status,raw['first']['error']])
    actual = raw['first']['results']
    checks = {}
    for key, value in expected.items():
        rec = actual.get(key,{})
        if (rec.get('outcome')!=value or rec.get('verification')!='VERIFIED' or rec.get('exit')!=0
                or rec.get('official')!=0 or rec.get('acceptance') is not None or rec.get('gate')!='REVIEW_ONLY'):
            errors.append([key,value,rec.get('outcome')])
        for name,ok in rec.get('checks',{}).items():
            if name in checks or ok is not True:
                errors.append([key,name,ok])
            checks[name]=ok
    if set(checks)!=set(inventory) or len(checks)!=38:
        errors.append(['checks',sorted(set(inventory)^set(checks))])
    if raw['first']['dispatched'] != list(expected) or raw['first']['official']!='0/29':
        errors.append(['path'])
    for name in required:
        if raw['controls'].get(name) is not True:
            errors.append(['control',name])
    return dict(ok=not errors,first_error=errors[:1],errors=errors,
                checks=checks,controls=len(required),observed=len(actual))
