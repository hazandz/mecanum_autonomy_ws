"""Cấp một lượt từ đúng job B23 đang chạy, kiểm lại trong namespace riêng."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess as sp
import sys
import time

from .data import ROOT, LITE, PPO, FROZEN, catalog, require, verify

JOB = '70da71a99d5d1438265d87c0f6af1fc6'
DIGEST = '824318ed780a379ebc2ee43064b9ddc140f7856f09be5d6140af8a66931764c8'
BASE = Path('/home/hazan/codex-artifacts/B23/PROJECT-FINALIZATION/PF03-R3-R1') / JOB
DB = 'file:/home/hazan/ubuntu-codex-mcp/.state3/jobs.sqlite?mode=ro'
ENTRY = ROOT/'demo/worker.py'
MIB = 1 << 20
RESERVE = 1073741824 + 449937408
# LITE cần giải quyết ACR §21.2 trước khi cấp lượt. Không tự mở lại khi Reset.
TARGETS = ('BASIC',)
PYTHON = ['/usr/bin/python3', '-I', '-B', '-u', str(ENTRY)]


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def sha(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def write(path, data):
    with path.open('x') as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())


def bridge():
    with sqlite3.connect(DB, uri=True, timeout=.45) as db:
        row = db.execute('select lane,request_id,brief,state,pid from jobs where job_id=?',
                         (JOB,)).fetchone()
    require(__debug__ and row and row[0] == 'B23' and digest(row[:3]) == DIGEST
            and row[3] == 'running', 'Sai job hoặc digest')
    pid = os.getpid()
    while pid > 1 and pid != row[4]:
        pid = int(Path(f'/proc/{pid}/stat').read_text().rsplit(') ', 1)[1].split()[1])
    require(pid > 1 and pid == row[4], 'Ngoài cây tiến trình Bridge')
    return pid


def resources(growth=0):
    m = {k: int(v)*1024 for k, v, *_ in map(str.split, Path('/proc/meminfo').read_text().splitlines())}
    fs = os.statvfs('.')
    head = m['MemAvailable:'] - m['Dirty:'] - m['Writeback:'] - RESERVE
    free = fs.f_bavail * fs.f_frsize
    psi = {k: float(Path('/proc/pressure', k).read_text().split('avg10=')[1].split()[0])
           for k in ('memory', 'io')}
    require(head > growth and free > RESERVE + 128*MIB and fs.f_favail > 1024
            and psi['memory'] < 10 and psi['io'] < 50, 'Thiếu dự phòng OS/S2R hoặc PSI cao')
    return dict(time=time.time(), available=m['MemAvailable:'], head=head,
                swap=m['SwapFree:'], free=free, inodes=fs.f_favail, psi=psi)


def pins():
    lock = ROOT/'demo/frozen.sha256'
    verify(lock, FROZEN)
    files = list((ROOT/'demo').glob('*.py')) + [lock, ROOT/'demo/cad.png', ROOT/'demo/observer.config',
             ROOT/'scripts/demo_2d.sh', ROOT/'scripts/demo_3d.sh', ROOT/'research/model.sha256']
    for row in lock.read_text().splitlines():
        value, name = row.split()
        verify(ROOT/name, value)
        files.append(ROOT/name)
    return {str(path): sha(path) for path in sorted(files)}


def check_record(r, target, folder, now):
    require(target in TARGETS and r['target'] == target and r['mode'] == 'show'
            and r['seed'] == 671200000
            and r['epoch'] == (1 if target == 'BASIC' else 501) and r['job'] == JOB
            and r['authority'] == DIGEST and r['capacity'] == 1 and r['scene'] == 'fk00'
            and r['cwd'] == str(folder) and r['issued'] <= now < r['expires']
            and re.fullmatch('pf03-[0-9a-f]{32}', r['id'])
            and folder == BASE/r['id']/'research/gazebo_lite/fk00', 'Sai ràng buộc phiên')


def consume(folder, stamp):
    write(folder/'consumed.json', dict(binding=stamp, pid=os.getpid(), time=time.time()))


def isolation(part):
    cg = Path('/sys/fs/cgroup'+Path('/proc/self/cgroup').read_text().strip().split(':')[-1])
    require(cg.name == part+'.scope' and os.environ['GZ_PARTITION'] == part
            and os.environ['GZ_IP'] == '127.0.0.1'
            and os.environ['ROS_NAMESPACE'] == '/sim/'+part.replace('-', '_')
            and os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] == 'LOCALHOST'
            and 1 <= int(os.environ['ROS_DOMAIN_ID']) <= 101
            and [s.split(':')[0].strip() for s in Path('/proc/net/dev').read_text().splitlines()[2:]] == ['lo']
            and not any(Path('/dev').glob('tty?*')) and not Path('/dev/serial').exists(),
            'Sai cgroup, thiết bị hoặc mạng')
    return cg


def validate(stamp, target, role):
    folder = Path.cwd()
    r = json.loads((folder/'binding.json').read_bytes())
    check_record(r, target, folder, time.time())
    require(digest(r) == stamp and r['worker'] == bridge()
            and os.readlink('/proc/self/ns/net') != r['host_net']
            and not (folder/'batch').exists(), 'Sai hash, mạng hoặc batch')
    require(json.loads((BASE/'issued.json').read_bytes()) ==
            dict(id=r['id'], binding=stamp, job=JOB, authority=DIGEST), 'Sai lượt của job')
    cg = isolation(r['id'])
    env = dict(os.environ)
    if role not in ('monitor', 'basic'):
        owner = json.loads((folder/'consumed.json').read_bytes())
        require(owner['binding'] == stamp and owner['pid'] == int(env.pop('MONITOR'))
                and str(owner['pid']) in (cg/'cgroup.procs').read_text().split(), 'Sai monitor')
    entry = 'monitor' if role == 'basic' else role
    require(digest(sorted(env.items())) == r['env'] and sys.orig_argv == PYTHON+[entry, target, stamp],
            'Sai môi trường hoặc argv')
    for name, value in r['files'].items():
        verify(Path(name), value)
    if role == 'monitor':
        require((cg/'cgroup.procs').read_text().split() == [str(os.getpid())], 'Scope bận')
        consume(folder, stamp)
    else:
        if role == 'basic':
            owner = json.loads((folder/'consumed.json').read_bytes())
            require(target == 'BASIC' and owner['pid'] == os.getpid() and owner['binding'] == stamp,
                    'Sai lượt BASIC')
        write(folder/(role+'.json'), dict(pid=os.getpid(), ppid=os.getppid(), binding=stamp))
    return r, cg


def environment(folder, part, target, worker, limit):
    env = dict(HOME=str(folder/'home'), USER='hazan', LANG='C.UTF-8', PATH='/usr/bin:/bin',
               PYTHONDONTWRITEBYTECODE='1', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
               LP_NUM_THREADS='2', LIBGL_ALWAYS_SOFTWARE='1', QT_QPA_PLATFORM='xcb', QT_X11_NO_MITSHM='1',
               ROS_LOG_DIR=str(folder/'logs'), GZ_PARTITION=part, GZ_IP='127.0.0.1',
               ROS_DOMAIN_ID=str(secrets.randbelow(101)+1), ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST',
               ROS_NAMESPACE='/sim/'+part.replace('-', '_'), WORKER=str(worker), B23_MEM=str(limit))
    desktop = sp.check_output(['systemctl','--user','show-environment'], text=True)
    for line in desktop.splitlines():
        key, _, value = line.partition('=')
        if key in ('DISPLAY','XAUTHORITY'):
            env[key] = value
    require(re.fullmatch(r':\d+(\.\d+)?', env['DISPLAY']) and Path(env['XAUTHORITY']).is_file(),
            'Thiếu X11 cục bộ')
    if target == 'LITE':
        raw = sp.check_output(['/bin/bash','-ec','source /opt/ros/jazzy/setup.bash; env -0'],
                              cwd=folder, env=env)
        env = dict(item.split('=',1) for item in raw.decode().split('\0') if item)
        env['AMENT_PREFIX_PATH'] = ('/home/hazan/mecanum_autonomy_ws/ros2_ws/install/'
                                    'ROBOT_URDF_final_description:'+env['AMENT_PREFIX_PATH'])
    return env


def one(target, mode, worker):
    require(target in TARGETS and mode == 'show' and worker == bridge(), 'Ngoài phạm vi')
    part = 'pf03-'+secrets.token_hex(16)
    root = BASE/part
    root.mkdir(mode=0o700)
    folder = root/'research/gazebo_lite/fk00'
    folder.mkdir(parents=True)
    for name in ('home','logs','gui'):
        (folder/name).mkdir()
    print('DEMO_NEW', target, folder, flush=True)
    files = pins()
    before = resources((3000 if target == 'LITE' else 900)*MIB)
    limit = before['head']//4096*4096
    # Chừa ít nhất nửa phần CPU còn nhàn cho máy chủ và các lane khác.
    cpu = max(1, int((len(os.sched_getaffinity(0))-os.getloadavg()[0])/2))
    if target == 'LITE':
        from .lite import prepare
        files.update(prepare(folder, part, cpu))
    resources((3000 if target == 'LITE' else 900)*MIB)
    env = environment(folder, part, target, worker, limit)
    cmd = ['bwrap','--die-with-parent','--unshare-net','--ro-bind','/','/',
           '--dev','/dev','--proc','/proc','--tmpfs','/tmp',
           '--ro-bind','/tmp/.X11-unix','/tmp/.X11-unix','--bind',str(folder),str(folder),
           'systemd-run','--user','--scope','--unit='+part,
           '-p','MemoryMax='+str(limit),'-p','MemorySwapMax=0','-p',f'CPUQuota={cpu*100}%',
           'nice','-n','12','/usr/bin/env','-i']
    now = time.time()
    r = dict(target=target, mode=mode, job=JOB, authority=DIGEST, worker=worker,
             scope='Ủy quyền SIM theo job, ràng buộc do runner tạo', capacity=1, scene='fk00',
             seed=671200000, epoch=501 if target=='LITE' else 1, cwd=str(folder), id=part,
             issued=now, expires=now+120, files=files, resources=before,
             host_net=os.readlink('/proc/self/ns/net'), env=digest(sorted(env.items())),
             domain=env['ROS_DOMAIN_ID'], namespace=env['ROS_NAMESPACE'],
             launch=cmd, argv=PYTHON+['monitor',target,'<sha256(binding)>'],
             stop='Mất quyền, GUI, heartbeat, tài nguyên, sai nhịp, lỗi hoặc terminal',
             criteria='T5/hold và 4 SHA PF03' if target=='LITE' else 'Env, 100 ms, T5 và goal, đóng scope')
    stamp = digest(r)
    write(folder/'binding.json', r)
    write(BASE/'issued.json', dict(id=part, binding=stamp, job=JOB, authority=DIGEST))
    with (folder/'session.log').open('xb') as log:
        rc = sp.call(cmd+[k+'='+v for k,v in env.items()]+PYTHON+['monitor',target,stamp],
                     cwd=folder, stdout=log, stderr=sp.STDOUT)
    state = sp.check_output(['systemctl','--user','show',part+'.scope','-p','ActiveState'], text=True)
    write(folder/'exit.json', dict(rc=rc, state=state, time=time.time(), binding=stamp))
    require('ActiveState=inactive' in state, 'Scope chưa đóng')
    require(rc == 0, 'Kiểm tra session.log')
    return json.loads((folder/'result.json').read_bytes())['state']


def run(target, scene, mode):
    try:
        worker = bridge()
    except Exception as exc:
        raise PermissionError('RUNTIME_NOT_APPROVED · ngoài job B23 đã duyệt') from exc
    require(target in TARGETS and scene == catalog()['fk00'] and mode == 'show',
            'RUNTIME_NOT_APPROVED · chỉ kiểm BASIC fk00 --show trong PF03-R3-R1')
    fd = os.open(BASE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not (BASE/'issued.json').exists(), 'Job đã cấp lượt')
        require(one(target, mode, worker) == 'terminal', 'Phiên chưa đạt trạng thái cuối')
        return 0
    finally:
        os.close(fd)
