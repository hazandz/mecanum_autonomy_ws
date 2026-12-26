"""Schema thực thi cho hồ sơ A. XML là mô tả phép thử, không phải SDF."""
from pathlib import Path
from copy import deepcopy
import hashlib
import json
import os
import stat
import sys
from xml.etree import ElementTree as ET
import yaml
from wire import require

BASE = Path(__file__).absolute().parents[1]/'baseline'
INPUT = BASE/'inputs'
A = 'B2_GOAL_SETTLE_V1'
ROBOT = 'ROBOT_URDF_final_description/'
MAN = ROBOT+'manifests/b2/asset_manifest.json'
CFG = 'mecanum_nav_rl/config/v3/resolved/sim_train_local_training_goal_settle.resolved.json'
SCENARIO = 'mecanum_nav_rl/scenarios/local_training/'+A+'.json'
BRIDGE = 'mecanum_nav_bringup/config/bridge/local_training.runtime.yaml'
PIN = 'a61ece7198e9216825755229c5ed59b6dd896d75f81de369d1622e6bfa06ee62'
D10 = '81a39e48adbd2810b04bd074a2a3e264085f875ab1d935c937bea0dd0ae54b68'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def dump(x):
    return json.dumps(x,sort_keys=True,allow_nan=False,separators=(',',':')).encode()


def unique(items):
    result = {}
    for k,v in items:
        require(type(k) is str and k not in result,'duplicate/key')
        result[k] = v
    return result


def parse(raw):
    obj = json.loads(raw,object_pairs_hook=unique)
    dump(obj)
    return obj


class Strict(yaml.SafeLoader):
    def compose_node(self,parent,index):
        event = self.peek_event()
        require(not getattr(event,'anchor',None) and not getattr(event,'tag',None),'YAML/alias')
        return super().compose_node(parent,index)

    def construct_mapping(self,node,deep=False):
        return unique(self.construct_pairs(node,deep=True))


def read(root,rel):
    require(root.is_absolute() and '..' not in root.parts, 'root')
    parts = rel.split('/')
    require(all(p not in ('','.','..') and '\\' not in p for p in parts),'path')
    p = Path('/')
    for name in (*root.parts[1:],*parts[:-1]):
        p /= name
        s = p.lstat()
        require(stat.S_ISDIR(s.st_mode) and s.st_uid in (0,os.getuid()) and not s.st_mode&2,'directory')
    p /= parts[-1]
    s = p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and s.st_size<=32<<20,'file')
    with p.open('rb') as f:
        return f.read()


def canonical():
    refs = {n:h for h,n in (line.split('  ') for line in read(BASE,'SHA256SUMS').decode().splitlines())}
    require(sha(read(BASE,'SHA256SUMS'))==D10,'baseline')
    hashes = {}
    for name,h in refs.items():
        if name.startswith(('inputs/','head/mecanum_nav_rl/')):
            require(sha(read(BASE,name))==h,'input/hash')
            if name.startswith('inputs/'):
                hashes[name[7:]]=h
    m,c,s = [parse(read(INPUT,k)) for k in (MAN,CFG,SCENARIO)]
    binding = c['map_identity']['training_binding']
    require(binding['asset_manifest_sha256']==hashes[MAN] and binding['scenario_id']==A
            and binding['binding_status']=='BOUND' and m['world_id']==binding['world_id'],'binding')
    require(m['world_file_sha256']==hashes[m['world_file']]==s['identity']['world_file_sha256']
            and m['backend_contract'][BRIDGE]==hashes[BRIDGE],'world')
    require(len(m['resource_closure'])==12 and all(hashes[n]==h for n,h in m['resource_closure'].items()),'closure')
    require(m['scenario_artifacts'][A]['scenario_content_sha256']==s['identity']['scenario_content_sha256']
            and s['identity']['scenario_id']==A,'scenario')
    lib=Path('/opt/ros/jazzy/lib/libros_gz_bridge.so')
    require(all(stat.S_ISDIR(p.lstat().st_mode) for p in lib.parents) and
            stat.S_ISREG(lib.lstat().st_mode) and lib.stat().st_uid==0 and
            sha(lib.read_bytes())==PIN,'converter')
    return dict(schema='dp13.original/1',scene=A,files=hashes,source=D10,
                config=c['provenance']['config_hash'],scenario=s['identity']['scenario_content_sha256'],
                converter=PIN),m,c,s


class Blocked(Exception):
    pass


def dependency(version):
    if version!='2.10.6':
        raise Blocked('pydantic==2.10.6')


def validate_v3(m,c,s):
    try:
        import pydantic
    except ImportError as e:
        raise Blocked('pydantic==2.10.6') from e
    dependency(pydantic.__version__)
    sys.path.insert(0,str(BASE/'head/mecanum_nav_rl'))
    from mecanum_nav_rl.config.v3_models import ResolvedConfigV3
    from mecanum_nav_rl.config.v3_validators import validate_resolved_config_v3
    from mecanum_nav_rl.config.v3_hashing import config_v3_sha256
    from mecanum_nav_rl.tasks.scenario_artifact import (
        ScenarioArtifactLoader,ScenarioArtifactLoadStatus,scenario_artifact_sha256)
    validate_resolved_config_v3(ResolvedConfigV3.model_validate(c))
    unsigned = deepcopy(c)
    h = unsigned['provenance'].pop('config_hash')
    require(config_v3_sha256(unsigned)==h,'config/hash')
    unsigned = deepcopy(s)
    h = unsigned['identity'].pop('scenario_content_sha256')
    require(scenario_artifact_sha256(unsigned)==h==m['scenario_artifacts'][A]['scenario_content_sha256'],'scenario/hash')
    result = ScenarioArtifactLoader(expected_gazebo_world_name=m['world_id'],
                                    expected_world_file_sha256=m['world_file_sha256']).load(s)
    require(result.status is ScenarioArtifactLoadStatus.READY and result.artifact.identity.scenario_id==A,'loader')


ORIGINAL = b"""<fixture kind="SYNTHETIC"><uri>model://mecanum_b2</uri><sensor profile="B2_GENERIC_2D_V1" frame="lidar_frame" count="500"/><plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"/><plugin filename="mecanum_sim_backend_system" name="mecanum_sim_backend::BackendSystem"/><plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/></fixture>"""
DERIVED = b"""<fixture kind="SYNTHETIC"><uri>model://mecanum_b2</uri><sensor profile="B2_GENERIC_2D_V1" frame="lidar_frame" count="500"/><plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"/><observation access="read-only" topic="/b2/scan"/></fixture>"""
NAMES = ('original.xml','derived.xml','scan.yaml')


def fixtures():
    return dict(zip(NAMES,[ORIGINAL,DERIVED,yaml.safe_dump(
        [yaml.load(read(INPUT,BRIDGE),Loader=Strict)[1]],sort_keys=True).encode()]))


def schema(origin,files):
    return dict(schema='dp13.derived/1',kind='SYNTHETIC',scene=A,
                parent_sha256=sha(dump(origin)),files={k:sha(v) for k,v in files.items()})


def validate(root,origin_raw,derived_raw):
    require(type(origin_raw) is bytes and type(derived_raw) is bytes and
            max(len(origin_raw),len(derived_raw))<=16384,'manifest size')
    origin = parse(origin_raw)
    require(dump(origin)==dump(canonical()[0]),'original')
    d = parse(derived_raw)
    require(type(d) is dict and type(d.get('files')) is dict and set(d['files'])==set(NAMES),'paths')
    files = {n:read(root,n) for n in NAMES}
    require(dump(d)==dump(schema(origin,files)),'derived')
    for name,raw in files.items():
        require(len(raw)<=4096,'size')
        if name.endswith('.xml'):
            # Danh sách cho phép đóng, không nhận DTD, namespace, plugin hoặc URI khác.
            require(raw==(ORIGINAL if name=='original.xml' else DERIVED),'XML')
            ET.fromstring(raw)
        else:
            obj = yaml.load(raw,Loader=Strict)
            require(dump(obj)==dump([yaml.load(read(INPUT,BRIDGE),Loader=Strict)[1]]),'YAML')
    return sha(dump(d))
