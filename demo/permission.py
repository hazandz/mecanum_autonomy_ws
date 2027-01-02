"""Quyền trình diễn cục bộ. Không có đường cấp quyền Owner trong ứng dụng."""
import fcntl
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import subprocess as sp
import time

from .data import ROOT, require, verify, catalog
from .session import digest, sha, write, resources, MIB

PROFILE = 'PRESENTATION_SIM_V1'
BASE = 'ae21f11463385c5619e96c79707b8e59be13841a'
BRANCH = 'project-finalization/pf03-r6-live-sim-20270102'
AUTH = Path('/var/lib/mecanum-presentation/active.json')
USER = Path('/home/hazan')
SITE = USER/'.local/lib/python3.12/site-packages'
RUNS = USER/'codex-artifacts/B23/PROJECT-FINALIZATION/DEMO_NEW'
PRESETS = ('fk00', 'fk16', 'fk44')
TARGETS = ('2d', '3d')
ENTRY = ROOT/'demo/present.py'
PYTHON = ['/usr/bin/python3', '-I', '-B', '-u', str(ENTRY)]
LOCAL = 'Chưa kích hoạt PRESENTATION_SIM_V1 hoặc đã thu hồi. Dùng Phát lại FINAL48.'


def layout(scene):
    from .world import solids
    require(scene.key in PRESETS and scene == catalog()[scene.key], 'Chỉ nhận preset đã ghim')
    boxes = solids(scene)
    require((boxes['X-1'][1], boxes['X1'][0], boxes['Y-1'][3], boxes['Y1'][2])
            == (-4, 4, -4, 4), 'Biên phòng')
    if scene.box:
        l, r, b, t = scene.box
        require(-4 < l < r < 4 and -4 < b < t < 4, 'Hộp ngoài phòng')
    for x, y in (scene.start[:2], scene.goal):
        for l, r, b, t, _ in boxes.values():
            require(math.hypot(max(l-x, 0, x-r), max(b-y, 0, y-t)) > math.hypot(.2, .14)+.05,
                    'Vùng xe hoặc đích chồng lấn')
    require(math.dist(scene.start[:2], scene.goal) > .05, 'Đã ở đích')


def dependencies(target):
    require(target in TARGETS, 'Ngoài phạm vi')
    files = {}
    for line in (ROOT/'demo/presentation.sha256').read_text().splitlines():
        mode, value, name = line.split()
        if mode in ('both', target):
            verify(Path(name), value)
            files[name] = value
    require(files, 'Thiếu khóa phụ thuộc')
    return files


def sources():
    # Kể cả tệp bị gitignore trong đường import và script.
    files = {}
    for name in ('demo', 'research', 'scripts', 'artifacts/models/tailfk',
                 'ros2_ws/src/ROBOT_URDF_final_description/meshes'):
        for p in sorted((ROOT/name).rglob('*')):
            require(not p.is_symlink(), 'Liên kết ngoài nguồn')
            if p.is_file():
                files[str(p.relative_to(ROOT))] = sha(p)
    return digest(files)


def receipt():
    require(AUTH.is_file() and not (RUNS/'REVOKED').exists(), LOCAL)
    for p in (AUTH, *AUTH.parents):
        require(not p.is_symlink() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022, LOCAL)
    r = json.loads(AUTH.read_bytes())
    require(r['profile'] == PROFILE and r['decision'] == 'ACTIVE_SIM_ONLY'
            and r['base'] == BASE and r['uid'] == os.getuid() == 1000
            and r['root'] == str(ROOT) and r['host'] == sha(Path('/etc/machine-id'))
            and r['ref'] == BRANCH and r['presets'] == list(PRESETS)
            and r['targets'] == list(TARGETS) and r['capacity'] == 1
            and r['activated'] <= time.time() < r['expires']
            and all(re.fullmatch('[0-9a-f]{64}', r[k]) for k in ('audit','decision_sha256','source'))
            and all(re.fullmatch('[0-9a-f]{40}', r[k]) for k in ('candidate','amendment')), LOCAL)
    return r


def authorize(target, scene):
    r = receipt()
    require(sys.orig_argv == PYTHON+[target] and target in TARGETS and __debug__, 'Lệnh không đúng')
    require(not any(k.startswith('SSH_') for k in os.environ)
            and re.fullmatch(r':\d+(\.\d+)?',os.environ.get('DISPLAY',''))
            and os.environ.get('QT_QPA_PLATFORM','xcb') in ('xcb','wayland')
            and not any(k in os.environ for k in ('LD_PRELOAD','PYTHONHOME','QT_PLUGIN_PATH','BASH_ENV')),
            'Chỉ dùng desktop cục bộ với môi trường sạch')
    def git(*args):
        return sp.check_output(['/usr/bin/git','--no-optional-locks',*args], cwd=ROOT,
                               text=True, timeout=10).strip()
    require(git('branch','--show-current') == BRANCH and git('rev-parse','HEAD') == r['candidate']
            and git('rev-parse','origin/integration/implementation') == r['amendment']
            and git('rev-parse',r['amendment']+'^') == BASE and not git('status','--porcelain')
            and r['source'] == sources(), 'Sai commit, quyền tích hợp hoặc hash nguồn')
    layout(scene)
    dependencies(target)
    return r


def lock(path):
    file = path.open('rb')
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        file.close()
        raise ValueError('Đã có phiên SIM trên máy') from None
    return file


def isolated(part, host):
    from .session import isolation
    cg = isolation(part)
    require(os.readlink('/proc/self/ns/net') != host and not Path('/run/user').exists()
            and not Path('/dev/bus').exists()
            and not Path('/dev/usb').exists() and not Path('/dev/i2c-0').exists() and not Path('/dev/dri').exists()
            and not Path('/sys/class').exists() and not Path('/dev/mem').exists()
            and not any(k.startswith(('SSH_', 'DBUS_', 'LD_PRELOAD', 'ROS_DISCOVERY_SERVER'))
                        for k in os.environ)
            and 'CapEff:\t0000000000000000' in Path('/proc/self/status').read_text()
            and not Path('/proc/net/route').read_text().splitlines()[1:]
            and not Path('/proc/net/tcp').read_text().splitlines()[1:],
            'Không chứng minh được cô lập SIM')
    return cg


def sandbox(folder, target, env, external):
    cmd = ['/usr/bin/bwrap','--die-with-parent','--new-session','--unshare-net','--unshare-pid',
           '--unshare-ipc','--unshare-uts','--cap-drop','ALL','--proc','/proc','--dev','/dev',
           '--tmpfs','/tmp','--tmpfs','/run','--clearenv']
    paths = ['/usr','/etc','/sys/fs/cgroup',ROOT,SITE,AUTH.parent,folder.parent.parent.parent]
    if target == '3d':
        match = re.fullmatch(r':(\d+)(\.\d+)?', env['DISPLAY'])
        authority = Path(env['XAUTHORITY'])
        require(match and authority.is_file() and not authority.is_symlink()
                and authority.stat().st_uid==os.getuid() and
                (authority.resolve()==USER/'.Xauthority' or
                 authority.resolve().is_relative_to('/run/user/1000')), 'Cần X11 cục bộ')
        paths.extend(['/opt/ros/jazzy','/tmp/.X11-unix/X'+match[1],*external])
        cmd.extend(['--ro-bind',str(authority),'/run/xauth'])
        env['XAUTHORITY']='/run/xauth'
    for p in paths:
        cmd.extend(['--ro-bind',str(p),str(p)])
    for name in ('bin', 'lib', 'lib64', 'sbin'):
        cmd.extend(['--symlink','usr/'+name,'/'+name])
    cmd.extend(['--bind',str(folder),str(folder),'--chdir',str(folder)])
    for p in folder.iterdir():
        if p.is_file():
            cmd.extend(['--ro-bind',str(p),str(p)])
    env['PWD']=str(folder)
    for k,v in env.items():
        cmd.extend(['--setenv',k,v])
    return cmd


def issue(target, scene):
    auth = authorize(target, scene)
    require(RUNS.resolve()==RUNS, 'Sai gốc lưu vết')
    handle = lock(AUTH)
    try:
        part = 'pf03-'+secrets.token_hex(16)
        root = RUNS/part
        folder = root/'research/gazebo_lite'/scene.key
        root.mkdir(mode=0o700, parents=True)
        folder.mkdir(parents=True)
        for name in ('home','logs','gui'):
            (folder/name).mkdir()
        m = resources((3000 if target == '3d' else 900)*MIB)
        external = []
        env = dict(HOME=str(folder/'home'), USER='hazan', LANG='C.UTF-8', PATH='/usr/bin:/bin',
                   PYTHONDONTWRITEBYTECODE='1', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
                   LP_NUM_THREADS='2', LIBGL_ALWAYS_SOFTWARE='1', QT_QPA_PLATFORM='xcb',
                   QT_X11_NO_MITSHM='1', ROS_LOG_DIR=str(folder/'logs'), GZ_PARTITION=part,
                   GZ_IP='127.0.0.1', ROS_DOMAIN_ID=str(secrets.randbelow(101)+1),
                   ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST', ROS_NAMESPACE='/sim/'+part.replace('-','_'))
        if target == '3d':
            from .native import prepare
            external = prepare(folder, scene)
            raw = sp.check_output(['/bin/bash','-ec','source /opt/ros/jazzy/setup.bash; env -0'],
                                  cwd=folder, env=env)
            env = dict(s.split('=',1) for s in raw.decode().split('\0') if s)
            env.update(DISPLAY=os.environ['DISPLAY'], XAUTHORITY=os.environ['XAUTHORITY'])
        cmd = ['/usr/bin/systemd-run','--user','--scope','--unit='+part,
               '-p','MemoryMax='+str(m['head']//4096*4096),'-p','MemorySwapMax=0',
               '-p','RuntimeMaxSec=1800','/usr/bin/nice','-n','12']
        cmd += sandbox(folder, target, env, external)
        files = {p.name:sha(p) for p in folder.iterdir() if p.is_file()}
        r = dict(profile=PROFILE, evidence='DEMO_NEW', authority=digest(auth), capacity=1,
                 target=target, scene=scene.key, seed=scene.seed, world=scene.world,
                 epoch=scene.epoch if target=='3d' else 1, id=part, cwd=str(folder),
                 host_net=os.readlink('/proc/self/ns/net'), issued=time.time(),
                 source=auth['source'], files=files, env=digest(sorted(env.items())),
                 domain=env['ROS_DOMAIN_ID'], namespace=env['ROS_NAMESPACE'],
                 policy_ms=100, control_ms=20, physics_ms=10, model='tailFK/396272',
                 candidate=auth['candidate'], amendment=auth['amendment'])
        require(auth == receipt(), LOCAL)
        write(folder/'binding.json',r)
        cmd += ['--ro-bind',str(folder/'binding.json'),str(folder/'binding.json')]
        return handle,folder,cmd+PYTHON+['worker',digest(r)]
    except BaseException:
        handle.close()
        raise


def consume(stamp):
    folder = Path.cwd()
    r = json.loads((folder/'binding.json').read_bytes())
    auth = receipt()
    scene = catalog()[r['scene']]
    layout(scene)
    require(__debug__ and sys.orig_argv == PYTHON+['worker',stamp] and digest(r)==stamp
            and r['authority']==digest(auth) and r['profile']==PROFILE and r['capacity']==1
            and r['source']==auth['source']==sources() and r['target'] in TARGETS
            and re.fullmatch('pf03-[0-9a-f]{32}',r['id']) and 0<=time.time()-r['issued']<30
            and str(folder)==r['cwd'] and folder==RUNS/r['id']/'research/gazebo_lite'/scene.key
            and r['world']==scene.world and r['seed']==scene.seed and not Path('batch').exists()
            and digest(sorted(os.environ.items()))==r['env'], 'Sai ràng buộc phiên')
    for name,value in r['files'].items():
        verify(folder/name,value)
    require(set(r['files'])==({ 'base.inc','control.inc','obs.inc','observe.inc','close.inc',
                                  'launch.inc','experiment.inc','runner.inc','case.json','bias.json',
                                  'seed.json','mode','model','model.urdf','boxes.sdf','scenes.json',
                                  'presentation.config'} if r['target']=='3d' else set()),'Thiếu cấu hình')
    dependencies(r['target'])
    isolated(r['id'],r['host_net'])
    require(os.getpid()==2 and r['epoch']==(scene.epoch if r['target']=='3d' else 1)
            and r['candidate']==auth['candidate'] and r['amendment']==auth['amendment']
            and r['domain']==os.environ['ROS_DOMAIN_ID'] and r['namespace']==os.environ['ROS_NAMESPACE'],
            'Sai PID, domain, namespace hoặc nguồn')
    # Khóa cấp phát do giao diện giữ. Khóa thực thi riêng sống đến khi worker thoát.
    with AUTH.open('rb') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise ValueError('Thiếu chủ cấp phát')
    capacity = os.open(AUTH.parent,os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(capacity,fcntl.LOCK_EX | fcntl.LOCK_NB)
    write(folder/'consumed.json',dict(binding=stamp, pid=os.getpid(), time=time.time()))
    return r,scene
