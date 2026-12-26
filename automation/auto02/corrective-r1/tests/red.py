"""Legacy counterexample only, no historical writes or live dispatch."""
import copy, subprocess, json
from unittest.mock import patch
from controller import Journal, data, workflow, digest, inventory, Blocked, E
s=Journal().read()
record=data(E/s['task']/'primary0-audit.peer.json')
def harness(argv,env,stdin,seconds,cap):
    r=subprocess.run(argv,env={'PATH':'/usr/bin'},input=stdin,capture_output=True,timeout=seconds)
    assert len(r.stdout)+len(r.stderr)<cap
    return dict(exit=r.returncode),r.stdout,r.stderr
mixed="Boolean witness supplied. Snapshot digest and audit identity remain unverified."
print('legacy',digest(inventory()))
try: workflow.check(s)
except Blocked as exc: print('F01',s['pending'],s['approved'],str(exc))
else: raise AssertionError('unexpected legacy acceptance')
failed=[]
with patch.object(workflow,'keep',side_effect=lambda st,k,row:digest(row)),patch.object(workflow.f,'_owned',side_effect=harness):
    for name,lim in [('original',record['result']['limitations']),('mixed',[mixed]),
                     ('digest',['Boolean witness valid but digest wrong']),
                     ('identity',['Boolean schema witness valid but identity wrong']),
                     ('missing',['Boolean witness supplied but evidence missing']),
                     ('schema',['Schema verified but snapshot not checked']),
                     ('unknown',['Other']),('no-code',[{}]),('type',[1]),
                     ('conflict',[{'id':'L','status':'OPEN'},{'id':'L','status':'RESOLVED'}])]:
        st=copy.deepcopy(s)
        a=copy.deepcopy(record)
        a['result']['limitations']=lim
        try:
            workflow.adjudicate(st,a,'synthetic')
            outcome='APPROVED' if st['approved'] else 'NOT_APPROVED'
        except (Blocked,AttributeError) as e:
            outcome=type(e).__name__+': '+str(e)
        print(json.dumps(dict(id=name,limitations=lim,expected='BLOCKED',observed=outcome)))
        if outcome=='APPROVED':failed.append(name)
assert not failed,failed
