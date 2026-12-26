"""Fixed offline plans. No model-controlled parameters."""
from base import *
from base import _owned
from fixture import python_capsule
import tempfile
import xml.etree.ElementTree as ET

V=ROOT.parent/'.venvs/b23-local-training-pydantic-2.10.6-py312'
BUILD=ROOT.with_name('b23-build')
R=REPO/'ros2_ws/src'
SEL='d8f5a36438f260f28f01afa200b838fd78a9a4d0b949c4f5208245d491243184'
NATIVE={'test_receipt_gate':('80973f24c6fc57fa715c475c0809c5a2f5cfa653f2b0cb867178b3704bc35704',39),
        'test_contact_coverage':('a18ae625c9c2ce2de1e9b33cb8658b61a23befc73a245226d73e685ab9e83459',9)}


def build_plan():
    paths=[str(R/k) for k in ('mecanum_nav_rl_interfaces','ROBOT_URDF_final_description',
            'mecanum_sim_backend','mecanum_nav_rl','mecanum_nav_bringup')]
    return dict(mode='PLAN_ONLY_BINDING_REUSED',env={'MAKEFLAGS':'-j2','CMAKE_BUILD_PARALLEL_LEVEL':'2'},
        command=[str(V/'bin/python'),'-Bs','/usr/bin/colcon','--log-base',str(Z/'future-log'),
          'build','--paths',*paths,'--build-base',str(Z/'future-build'),'--install-base',
          str(Z/'future-install'),'--merge-install','--parallel-workers','2','--cmake-args',
          '-DCMAKE_BUILD_TYPE=Release','-DPython3_EXECUTABLE='+str(V/'bin/python')])


def nodes(action):
    require(sha(safe(SRC/'selection.json'))==SEL,'test selection drift')
    if action=='selected':
        return [str(R/'mecanum_nav_rl/test'/('test_b23_m3_'+k+'.py')) for k in ('transaction','verifier')]+[
               str(R/'mecanum_nav_rl_interfaces/test/test_local_training_interfaces.py')]
    require(action in ('process','runner'),'not a selection')
    v=data(SRC/'selection.json')[action]
    return [str(R/v['path'])+'::'+k for k in v['methods']]


def plan(action,work):
    common=['-Bs','-m','pytest','--noconftest','-vv','-p','no:cacheprovider']
    if action in ('regression01','self-test'):
        oldtest=action=='regression01'
        test=ROOT/'tests/test_auto.py' if oldtest else Z/'tests/test_auto02.py'
        return ['/usr/bin/python3',*common,str(test),'--junitxml='+str(work/'out.xml')],dict(
            ENV,PYTHONPATH=str(ROOT) if oldtest else str(SRC)+':'+str(ROOT))
    require(action in ('runner','process','selected',*NATIVE),'not allowlisted')
    cmd=python_capsule()
    for d in ('/opt/ros/jazzy',str(REPO),str(INSTALL),str(V),'/etc/ld.so.cache','/etc/passwd'):
        cmd+=['--ro-bind',d,d]
    cmd+=['--bind',str(work),'/out','--chdir','/tmp']
    ros='/opt/ros/jazzy'
    env=dict(ENV,HOME='/tmp',TMPDIR='/tmp',AMENT_PREFIX_PATH=str(INSTALL)+':'+ros,
             LD_LIBRARY_PATH=str(INSTALL/'lib')+':'+ros+'/lib:'+ros+'/lib/x86_64-linux-gnu:/usr/lib/x86_64-linux-gnu/blas:/usr/lib/x86_64-linux-gnu/lapack',
             PYTHONPATH=':'.join([str(R/'mecanum_nav_rl/test'),str(INSTALL/'lib/python3.12/site-packages'),
                                  ros+'/lib/python3.12/site-packages']))
    if action in NATIVE:
        binary=safe(BUILD/'mecanum_sim_backend'/action,(BUILD,))
        require(sha(binary)==NATIVE[action][0],'binary drift')
        return cmd+['--ro-bind',str(binary),'/test','/test','--gtest_output=xml:/out/out.xml'],env
    return cmd+[str(V/'bin/python'),*common,'--import-mode=importlib','--junitxml=/out/out.xml',*nodes(action)],env


def run_one(action,out):
    clock(START)
    require(action in ('self-test','regression01','selected','runner','process',*NATIVE),'denied')
    n={'self-test':82,'regression01':118,'selected':38,'runner':15,'process':8,**{k:v[1] for k,v in NATIVE.items()}}
    with tempfile.TemporaryDirectory(dir=safe(TMP)) as work:
        work=Path(work)
        cmd,env=plan(action,work)
        stats,stdout,stderr=_owned(cmd,env,b'',120,2<<20,ROOT if action=='regression01' else Z)
        files={}
        for k,content in [('stdout',stdout),('stderr',stderr)]:
            files[k]=write(out/(action+'.'+k),content)
        xml=work/'out.xml'
        count=0
        green=False
        if xml.exists():
            raw=safe(xml,(TMP,)).read_bytes()
            files['xml']=write(out/(action+'.xml'),raw)
            root=ET.fromstring(raw)
            rows=root.findall('.//testcase')
            count=len(rows)
            green=identity_ok(action,root) and bool(rows) and not any(root.findall('.//'+k) for k in ('failure','error','skipped'))
            green=green and all(t.get('status','run')=='run' for t in rows)
            green=green and not any(w in stdout for w in (b'XPASS',b'XFAIL'))
        ok=green and stats['exit']==0 and count==n.get(action,count)
        result=dict(action=action,stats=stats,argv=cmd,hashes=files,count=count,passed=ok)
        write(out/(action+'.json'),result)
        require(ok,'test failed: '+str(out)+'/'+action)
        return count


def execute(action):
    require(action in ('runner','process','selected','regression01','self-test'),'action denied')
    verify()
    clock(START)
    resources()
    out=E/(action+'-'+uuid.uuid4().hex)
    j,state=ledger(action)
    reserve_action(j,state,out.name)
    out.mkdir()
    write(out/'started.json',dict(operation=out.name,action=action,source=digest(inventory()),
        time=time.time(),policy=P))
    seq=[action]+(list(NATIVE) if action=='selected' else [])
    results={}
    for k in seq:
        try:
            results[k]=run_one(k,out)
        except Blocked:
            # Only fully observed terminal failures are eligible for a later bounded recovery.
            report=out/(k+'.json')
            if report.exists() and data(report)['stats']['exit']!=0:
                state['records'][out.name]=result_hashes(out)
                state.update(pending=None,failed=True)
                j.save(state)
            raise
    verify()
    write(out/'end.json',results)
    state['records'][out.name]=result_hashes(out)
    state.update(pending=None,failed=False)
    j.save(state)
    return dict(results=results,path=str(out))


def identity_ok(action,root):
    p=safe(SRC/'test-ids.json')
    require(sha(p)=='7480cce951dd402b3fb49e18499e18f331727b5f936eacee41c8928ca18a0ff2','test contract drift')
    expected=data(p)[action]
    rows=sorted([u.get('name',''),x.get('classname',''),x.get('name','')]
                for u in root.iter('testsuite') for x in u.findall('testcase'))
    return len(root.findall('.//testcase'))==len(expected) and rows==expected


def result_hashes(out):
    return {f.name:sha(safe(f,(E,TMP))) for f in out.iterdir()}


def ledger_state(j,base,action,seed=None):
    prior=j.read()
    if prior is None:
        require(seed is not None,'ledger missing')
        prior=seed
    require(prior['pending'] is None and prior['action']==action,'unreconciled action')
    found={p.name for p in base.glob(action+'-*') if p.is_dir() or p.is_symlink()}
    require(set(prior['records'])==found,'unknown prior side effect')
    for name,h in prior['records'].items():
        d=safe(base/name,(E,TMP))
        require(result_hashes(d)==h,'prior result drift')
    return prior


def reserve_action(j,state,op):
    require(state['pending'] is None and op not in state['records'],'duplicate action')
    if state['failed']:
        require(state['recoveries']<2,'infrastructure limit')
        state['recoveries']+=1
    state['pending']=op
    j.save(state)


def ledger(action):
    # A legacy failure has a known exit plus a later completed recovery.
    pin=safe(Z/'manifests/freeze1.json')
    require(sha(pin)=='e917d2ac388e29f577311046a0463f501f251489d600f9b1067826677615bbca','seed drift')
    frozen=data(pin)['evidence']
    records={}
    failures=0
    for path,h in frozen.items():
        parts=Path(path).parts
        if len(parts)==3 and parts[1].startswith(action+'-'):
            records.setdefault(parts[1],{})[parts[2]]=h
    for name,files in records.items():
        if 'end.json' not in files:
            terminal=safe(E/name/(action+'.json'))
            require(sha(terminal)==files[terminal.name] and data(terminal)['stats']['exit']!=0,
                    'unverified legacy action')
            failures+=1
    directory=S/('ledger-'+action)
    if not directory.exists():directory.mkdir()
    j=Journal(directory)
    seed=dict(action=action,records=records,recoveries=failures,failed=False,pending=None)
    return j,ledger_state(j,E,action,seed)
