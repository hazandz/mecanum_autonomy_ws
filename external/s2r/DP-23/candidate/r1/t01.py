"""T01 riêng. Không thực thi vòng lặp suite hay khởi tạo nhóm khác."""
import ast,sys,site,time,importlib,importlib.metadata as md
from pathlib import Path
from copy import deepcopy
def offline(event,args):
    if event.startswith(('socket.','subprocess.','os.system')): raise RuntimeError(event)
sys.addaudithook(offline)
d=Path(__file__).resolve().parent
root=d
src=root/'src'
lib=root/'baseline/head/mecanum_nav_rl'
print('monotonic',time.monotonic(),sys.executable,sys.path)
assert sys.flags.isolated and sys.dont_write_bytecode and not site.ENABLE_USER_SITE and __debug__
assert Path(sys.prefix)==Path('/__S2R_A__/DP-14/venv')
for pkg,version in [('pydantic','2.10.6'),('pydantic_core','2.27.2'),('annotated_types','0.8.0'),('typing_extensions','4.16.0'),('yaml','6.0.2')]:
    obj=importlib.import_module(pkg)
    actual=md.version('PyYAML' if pkg=='yaml' else pkg)
    assert actual==version and Path(obj.__file__).resolve().is_relative_to(Path('/__S2R_A__/DP-14/venv'))
    print('PASS',pkg,actual,obj.__file__)
import pydantic
assert pydantic.__version__=='2.10.6'
sys.path.insert(0,str(src))
import contracts as ct
assert ct.BASE==root/'baseline'
origin,m,c,s=ct.canonical()
initial=deepcopy((m,c,s))
print('PASS canonical',origin)
assert len(origin['files'])==18 and len(m['resource_closure'])==12
def eq(label,expected,*actual):
    print(label,'kỳ vọng',expected,'thực tế',actual)
    assert actual and all(x==expected for x in actual),label
    print('PASS',label)
eq('config file','35ed125561ad0f0f781b98b59185c55a4fb49d399e5a2f546195d33e514fbd8b',ct.sha(ct.read(ct.INPUT,ct.CFG)),origin['files'][ct.CFG])
eq('scenario file','7561df0d72af05f391ffbbcf7d588268aa1fa22712cd657b54e964e6046158b9',ct.sha(ct.read(ct.INPUT,ct.SCENARIO)),origin['files'][ct.SCENARIO])
suite=src/'suite.py'
nodes=[n for n in ast.parse(suite.read_bytes()).body if isinstance(n,ast.FunctionDef) and n.name in ('reject','T01')]
assert [n.name for n in nodes]==['reject','T01']
print('suite',ct.sha(suite.read_bytes()),[(n.name,n.lineno,n.end_lineno) for n in nodes])
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(suite),'exec'),globals())
assert T01() is None
print('PASS T01 gốc không BLOCKED')
from mecanum_nav_rl.config.v3_models import ResolvedConfigV3
from mecanum_nav_rl.config.v3_validators import validate_resolved_config_v3
from mecanum_nav_rl.config.v3_hashing import config_v3_sha256
from mecanum_nav_rl.tasks.scenario_artifact import ScenarioArtifactLoader,ScenarioArtifactLoadStatus,scenario_artifact_sha256
for name,mod in list(sys.modules.items()):
    if name.startswith('mecanum_nav_rl.') and getattr(mod,'__file__',None):
        p=Path(mod.__file__).resolve()
        assert p==lib/('/'.join(name.split('.'))+'.py')
        print('PASS module',name,p,ct.sha(p.read_bytes()))
model=ResolvedConfigV3.model_validate(c)
assert type(model) is ResolvedConfigV3
print('PASS ResolvedConfigV3.model_validate',model.schema_version,model.runtime)
assert validate_resolved_config_v3(model) is None
print('PASS validate_resolved_config_v3')
uc=deepcopy(c)
ch=uc['provenance'].pop('config_hash')
eq('config canonical DP-12','01de524a889b9fdca15dd8ecbc875684dbda82138afded96b676d20be3809870',ch,model.provenance.config_hash,config_v3_sha256(uc))
b=c['map_identity']['training_binding']
t=c['training']['local_training']
i=s['identity']
a=m['scenario_artifacts'][ct.A]
eq('asset manifest',origin['files'][ct.MAN],b['asset_manifest_sha256'],ct.sha(ct.read(ct.INPUT,ct.MAN)))
eq('binding','BOUND',b['binding_status'])
eq('file',Path(ct.SCENARIO).name,a['file'])
eq('world',m['world_id'],b['world_id'],i['gazebo_world_name'],t['world_id'])
eq('world file',origin['files'][m['world_file']],m['world_file_sha256'],i['world_file_sha256'])
eq('bridge',origin['files'][ct.BRIDGE],m['backend_contract'][ct.BRIDGE])
eq('mapping',a['world_to_task_mapping'],t['world_to_task_mapping'])
eq('reference',a['coordinate_reference_id'],t['reference_source'],i['coordinate_reference_id'])
def loader(world=m['world_id'],digest=m['world_file_sha256']):
    return ScenarioArtifactLoader(expected_gazebo_world_name=world,expected_world_file_sha256=digest)
r=loader().load(s)
assert r.ready and r.status is ScenarioArtifactLoadStatus.READY and r.diagnostic_code is None
print('PASS ScenarioArtifactLoader.load',r.status,r.artifact.identity)
eq('scenario ID','B2_GOAL_SETTLE_V1',b['scenario_id'],t['scenario_goal_settle_id'],i['scenario_id'],r.artifact.identity.scenario_id)
us=deepcopy(s)
sh=us['identity'].pop('scenario_content_sha256')
eq('scenario canonical',a['scenario_content_sha256'],sh,scenario_artifact_sha256(us),r.artifact.identity.scenario_content_sha256)
def refused(label,fn,kind,why,location=None):
    try: fn()
    except Exception as e:
        assert type(e) is kind,(label,type(e))
        if location is None:
            assert str(e)==why,(label,str(e))
        else:
            errors=e.errors(include_input=False,include_url=False)
            assert len(errors)==1 and errors[0]['loc']==location and (errors[0]['type']==why or errors[0]['msg']==why),errors
        print('PASS âm',label,kind.__name__,location,why)
        return
    raise AssertionError(label)
for version in (None,'2.10.5'):
    refused('dependency '+str(version),lambda:ct.dependency(version),ct.Blocked,'pydantic==2.10.6')
refused('config unknown',lambda:ct.validate_v3(m,dict(c,unknown=1),s),pydantic.ValidationError,'extra_forbidden',('unknown',))
zero='0'*64
bad=deepcopy(c)
bad['provenance']['config_hash']=zero
refused('config hash',lambda:ct.validate_v3(m,bad,s),ValueError,'config/hash')
refused('scenario unknown',lambda:ct.validate_v3(m,c,dict(s,unknown=1)),pydantic.ValidationError,'extra_forbidden',('unknown',))
bad=deepcopy(c)
del bad['map_identity']['training_binding']['asset_manifest_sha256']
refused('BOUND thiếu hash',lambda:ct.validate_v3(m,bad,s),pydantic.ValidationError,'Value error, BOUND scenario requires an asset manifest SHA-256',('map_identity','training_binding'))
bad=deepcopy(m)
bad['scenario_artifacts'][ct.A]['scenario_content_sha256']=zero
refused('manifest lệch scenario',lambda:ct.validate_v3(bad,c,s),ValueError,'scenario/hash')
bad=deepcopy(s)
bad['identity']['scenario_content_sha256']=zero
refused('scenario sai hash',lambda:ct.validate_v3(m,c,bad),ValueError,'scenario/hash')
def denied(ld,obj,status,code):
    result=ld.load(obj)
    assert not result.ready and result.artifact is None and result.status is ScenarioArtifactLoadStatus[status] and result.diagnostic_code==code,result
    print('PASS âm loader',result.status,result.diagnostic_code)
denied(loader(),bad,'HASH_MISMATCH','scenario_content_sha256_mismatch')
denied(loader(),dict(s,unknown=1),'MALFORMED_TASK_DEFINITION','schema_validation_failed')
denied(loader(world='wrong_world'),s,'WORLD_IDENTITY_MISMATCH','expected_world_identity_mismatch')
denied(loader(digest=zero),s,'WORLD_IDENTITY_MISMATCH','expected_world_identity_mismatch')
assert initial==(m,c,s)
print('PASS T01 và kiểm bổ sung, không SKIP',time.monotonic())
