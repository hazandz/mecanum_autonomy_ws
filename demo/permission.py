"""Quyền trình diễn cục bộ. Không có đường cấp quyền Owner trong ứng dụng."""
import fcntl
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import socket
import struct
import subprocess as sp
import time

from .data import ROOT, require, verify, catalog
from .session import digest, sha, write

BASIC = '227a0087e94024e7e7ba25c47fcb6edda024233cd303f67b2997a80792739d4e'
HOST_MIN = 'b2684e5516ecf9ff4670a62825ee73468a8036b342b0b5caa71f153ae6c04930'
OBSERVED = 'ef9c401b97a4c3b04c6a7b5766aac501b8cd758346641c3849642725f78fd360'
PROFILE = 'PRESENTATION_SIM_V1'
BASE = 'ae21f11463385c5619e96c79707b8e59be13841a'
BRANCH = 'project-finalization/pf03-r6-r2-host-20270102'
AUTH = Path('/var/lib/mecanum-presentation/active.json')
ADMIN = AUTH.parent
IMAGE = Path('/opt/pf03-r2/root')
RUNS = ADMIN/'DEMO_NEW'
REVOKED = ADMIN/'stop/REVOKED'
SOCK = ADMIN/'service/start.sock'
ORIGIN = 'https://github.com/hazandz/mecanum_autonomy_ws.git'
GOV = 'project-finalization/pf03-r6-r2-authority-20270102'
MODEL = ['tailFK',1792,396272,
         '2204f7b7be65ff0290d5f0c8f3dec166aa112f9150da01c51ab6e3699fe9ffa2',
         '83da6c479049c1ea11b12337c3f78ffb7ee05d0cae4c40c237381f33066db970']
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


def installed(name):
    if name.startswith('/home/hazan/.local/lib/python3.12/site-packages/'):
        return Path('/usr/lib/python3/dist-packages')/name.split('/site-packages/')[1]
    if name.startswith('/home/'):
        return Path('/opt/pins')/Path(name).name
    return Path(name)


def dependencies(target, image=None):
    require(target in TARGETS, 'Ngoài phạm vi')
    files = {}
    for line in (ROOT/'demo/presentation.sha256').read_text().splitlines():
        mode, value, name = line.split()
        if mode in ('both', target):
            if image is not None:
                name = str(image/installed(name).relative_to('/'))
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


def lock(path):
    file = path.open('rb')
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        file.close()
        raise ValueError('Đã có phiên SIM trên máy') from None
    return file


def protected(path):
    for p in (path,*path.parents):
        require(not p.is_symlink() and p.stat().st_uid==0 and not p.stat().st_mode & 0o022, LOCAL)


def validate(r, now, host):
    require(r['profile']==PROFILE and r['decision']=='ACTIVE_SIM_ONLY' and r['base']==BASE
            and r['host']==host and r['uid']==1000 and type(r['issuer']) is int
            and r['issuer'] not in (0,1000) and r['issuer']>0
            and r['root']==str(IMAGE/'app') and r['ref']==BRANCH
            and r['presets']==list(PRESETS) and r['targets'] in (['2d'],list(TARGETS))
            and r['commands']==['./scripts/live_'+k+'.sh' for k in r['targets']]
            and r['capacity']==1 and r['model']==MODEL
            and all(type(r[k]) is int for k in ('activated','expires'))
            and 0<r['activated']<=now<r['expires']
            and all(re.fullmatch('[0-9a-f]{64}',r[k]) for k in
                    ('source','audit','decision_sha256','image','pins','acr','host_tools','proposal'))
            and all(re.fullmatch('[0-9a-f]{40}',r[k]) for k in ('candidate','amendment','canonical')),LOCAL)


def receipt():
    require(AUTH.is_file(),LOCAL)
    protected(AUTH)
    # Lỗi truy cập cũng phải khóa.
    try:
        REVOKED.lstat()
    except FileNotFoundError:
        require(REVOKED.parent.is_dir(),LOCAL)
    else:
        raise ValueError(LOCAL)
    r = json.loads(AUTH.read_bytes())
    validate(r,time.time(),sha(Path('/etc/machine-id')))
    require(ROOT==IMAGE/'app' and os.getuid() in (1000,r['issuer']),LOCAL)
    return r


def remote(r):
    refs = {'refs/heads/'+name:r[k] for name,k in
            ((BRANCH,'candidate'),(GOV,'amendment'),('integration/implementation','canonical'))}
    rows = sp.check_output(['/usr/bin/git','-c','http.followRedirects=false','ls-remote',
                            '--refs',ORIGIN,*refs],cwd='/',timeout=12,text=True,
                           env=dict(HOME='/nonexistent',PATH='/usr/bin:/bin',GIT_CONFIG_NOSYSTEM='1',
                                    GIT_CONFIG_GLOBAL='/dev/null',GIT_TERMINAL_PROMPT='0'))
    require(len(rows.splitlines())==len(refs) and
            {name:v for v,name in map(str.split,rows.splitlines())}==refs,LOCAL)


def audit(r):
    # Gói quyết định và kết luận được quản trị viên xác thực ngoài ứng dụng.
    for name,key in [('audit.json','audit'),('decision.json','decision_sha256'),
                     ('amendment.md','acr'),('proposal.md','proposal'),('host.sha256','host_tools')]:
        protected(ADMIN/name)
        verify(ADMIN/name,r[key])
    decision = json.loads((ADMIN/'decision.json').read_bytes())
    require(decision=={k:v for k,v in r.items() if k!='decision_sha256'},LOCAL)
    review = json.loads((ADMIN/'audit.json').read_bytes())
    require(review['status']=='INDEPENDENT_PASS' and all(review[k]==r[k] for k in
            ('base','candidate','amendment','canonical','proposal','source','image','pins',
             'acr','host_tools','model','targets','commands','presets','issuer','uid','host','root')),LOCAL)
    # Đối chiếu đúng mục đã duyệt kể cả khi §23.4 được tích hợp trước.
    section = (ADMIN/'proposal.md').read_bytes().split(b'\n## 24. ')
    canonical = (ADMIN/'amendment.md').read_bytes().split(b'\n## 24. ')
    require(len(section)==len(canonical)==2 and section[1]==canonical[1]
            and all(v.encode() in section[1] for v in
                    (BRANCH,GOV,BASE,r['candidate'],r['pins'],r['source'],BASIC,HOST_MIN,*MODEL[-2:])),LOCAL)
    for name,value in [('basic.sha256',BASIC),('host-min.sha256',HOST_MIN)]:
        protected(ADMIN/name)
        verify(ADMIN/name,value)
    require(review['basic']==BASIC and review['host_min']==HOST_MIN,LOCAL)
    if '3d' in r['targets']:
        protected(ADMIN/'observed.sha256')
        verify(ADMIN/'observed.sha256',OBSERVED)
        require(OBSERVED.encode() in section[1] and review['observed']==OBSERVED,LOCAL)
    protected(IMAGE)
    mount_flags = os.ST_RDONLY | os.ST_NOSUID | os.ST_NODEV
    require(os.statvfs(IMAGE).f_flag & mount_flags == mount_flags and IMAGE.is_mount(),LOCAL)
    mounts = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    entry, = [row for row in mounts if row[4]==str(IMAGE)]
    require(entry[3]=='/' and entry[entry.index('-')+1]=='squashfs'
            and not any(row[4].startswith(str(IMAGE)+'/') for row in mounts),LOCAL)
    require(sources()==r['source'] and sha(ROOT/'demo/presentation.sha256')==r['pins'],LOCAL)


def closure(root):
    """Ảnh phẳng chỉ đọc. Không nhận liên kết, inode chia sẻ, ACL hoặc capability."""
    import hashlib
    import stat
    h = hashlib.sha256()

    def walk(path):
        yield path
        if stat.S_ISDIR(path.lstat().st_mode):
            for child in sorted(path.iterdir()):
                yield from walk(child)

    for p in walk(root):
        st = p.lstat()
        require(st.st_uid==st.st_gid==0 and st.st_dev==root.stat().st_dev
                and not os.listxattr(p),LOCAL)
        if stat.S_ISREG(st.st_mode):
            require(st.st_nlink==1 and stat.S_IMODE(st.st_mode) in (0o444,0o555),LOCAL)
            v = sha(p)
        else:
            require(stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode)==0o555,LOCAL)
            v = ''
        h.update(json.dumps([str(p.relative_to(root)),st.st_mode,st.st_uid,st.st_gid,v]).encode()+b'\n')
    return h.hexdigest()


def preflight(r, target):
    require(target in TARGETS and target in r['targets'],LOCAL)
    audit(r)
    tools = set()
    require(set((ADMIN/'host-min.sha256').read_text().splitlines())
            <= set((ADMIN/'host.sha256').read_text().splitlines()),LOCAL)
    for row in (ADMIN/'host.sha256').read_text().splitlines():
        value,name = row.split()
        require(name.startswith(('/usr/','/lib/','/lib64/')),LOCAL)
        resolved = Path(name).resolve(strict=True)
        protected(resolved)
        require(not resolved.stat().st_mode & 0o6000 and not set(os.listxattr(resolved))
                & {'security.capability','system.posix_acl_access'},LOCAL)
        verify(Path(name),value)
        tools.add(name)
    require({'/usr/bin/'+s for s in ('python3','git','bwrap','systemctl','systemd-run','loginctl','nice','bash')}
            <= tools and '/usr/lib/git-core/git-remote-https' in tools,LOCAL)
    # Tập quan sát là cận dưới. Mọi tệp thêm vào, kể cả plugin nạp muộn,
    # đều phải thuộc digest của toàn ảnh đã được kiểm toán riêng.
    for row in (ADMIN/'basic.sha256').read_text().splitlines():
        value,name = row.split('  ',1)
        verify(IMAGE/Path(name).relative_to('/'),value)
    if target=='3d':
        for row in (ADMIN/'observed.sha256').read_text().splitlines():
            value,name = row.split('  ',1)
            if name.startswith('/usr/') and name not in tools:
                raise ValueError('Thiếu phụ thuộc host '+Path(name).name)
            verify(IMAGE/installed(name).relative_to('/'),value)
        require((IMAGE/'usr/bin/Xvfb').is_file(),'Thiếu Xvfb riêng')
    require(closure(IMAGE)==r['image'],LOCAL)
    dependencies(target,IMAGE)
    remote(r)
    require(receipt()==r,LOCAL)


def peer(sock, expected):
    pid,uid,_ = struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    require(uid==expected,'Sai UID đầu kênh')
    return pid


def authorize(target, scene):
    r = receipt()
    require(sys.orig_argv==PYTHON+[target] and target in TARGETS and os.getuid()==1000
            and __debug__ and not any(k.startswith('SSH_') for k in os.environ)
            and re.fullmatch(r':\d+(\.\d+)?',os.environ.get('DISPLAY',''))
            and not any(k in os.environ for k in ('LD_PRELOAD','PYTHONHOME','QT_PLUGIN_PATH','BASH_ENV')),
            'Chỉ dùng desktop cục bộ với môi trường sạch')
    require(ROOT==IMAGE/'app','Sai commit cài đặt')
    audit(r)
    require(target in r['targets'],LOCAL)
    layout(scene)
    return r


def packet(sock):
    if sock.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED):
        raw,anc,flags,_ = sock.recvmsg(8192,socket.CMSG_LEN(12))
        require(len(anc)==1 and anc[0][:2]==(socket.SOL_SOCKET,socket.SCM_CREDENTIALS)
                and anc[0][2]==sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12),LOCAL)
    else:
        raw,_,flags,_ = sock.recvmsg(8192)
    require(raw and not flags,'Đóng kênh hoặc quá kích thước')
    return json.loads(raw)


def send(sock, obj):
    data = json.dumps(obj,allow_nan=False).encode()
    require(len(data)<=8192 and sock.send(data)==len(data),'Lỗi kênh phiên')


def issue(target, scene):
    r = authorize(target,scene)
    sock = socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    try:
        sock.settimeout(90)
        sock.connect(str(SOCK))
        peer(sock,r['issuer'])
        nonce = secrets.token_hex(16)
        send(sock,dict(target=target,scene=scene.key,authority=digest(r),
                       nonce=nonce,requested=time.time()))
        b = packet(sock)
        require(b['nonce']==nonce and b['target']==target and b['scene']==scene.key and b['authority']==digest(r)
                and re.fullmatch('pf03-[0-9a-f]{32}',b['id']),LOCAL)
        sock.setblocking(False)
        return sock,RUNS/b['id']/'research/gazebo_lite'/scene.key,b
    except BaseException:
        sock.close()
        raise


def namespaces():
    return {n:os.readlink('/proc/self/ns/'+n) for n in ('net','ipc','pid','mnt','uts')}


def isolated(part, host):
    from .session import isolation
    cg = isolation(part)
    require(os.getpid()==2 and all(v!=host[k] for k,v in namespaces().items())
            and not any(Path(p).exists() for p in ('/run/user','/run/dbus','/dev/input','/dev/bus',
                '/dev/dri','/dev/mem','/sys/class','/tmp/.X11-unix','/run/xauth','/home/hazan',str(AUTH)))
            and not any(k.startswith(('SSH_', 'DBUS_', 'LD_PRELOAD','DISPLAY','XAUTHORITY',
                                       'WAYLAND_DISPLAY','ROS_DISCOVERY_SERVER')) for k in os.environ)
            and 'CapEff:\t0000000000000000' in Path('/proc/self/status').read_text()
            and not Path('/proc/net/route').read_text().splitlines()[1:]
            and not Path('/proc/net/tcp').read_text().splitlines()[1:],
            'Không chứng minh được cô lập SIM')
    return cg


def sandbox(image, folder, controls, env):
    require(not {'DISPLAY','XAUTHORITY','WAYLAND_DISPLAY'} & env.keys(),'Cấm desktop host')
    part = env['GZ_PARTITION']
    require(re.fullmatch('pf03-[0-9a-f]{32}',part),LOCAL)
    uid = os.getuid()
    cg = f'/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/{part}.scope'
    cmd = ['/usr/bin/bwrap','--die-with-parent','--new-session','--unshare-net','--unshare-pid',
           '--unshare-ipc','--unshare-uts','--cap-drop','ALL','--clearenv',
           '--ro-bind',str(image),'/','--proc','/proc','--dev','/dev',
           '--tmpfs','/tmp','--tmpfs','/run','--tmpfs','/var',
           '--tmpfs','/sys','--ro-bind',cg,cg,
           '--ro-bind',str(controls),'/run/ui','--ro-bind',str(folder.parents[1]),str(folder.parents[1]),
           '--bind',str(folder),str(folder),
           '--chdir',str(folder)]
    env['PWD']=str(folder)
    for k,v in env.items():
        cmd.extend(['--setenv',k,v])
    return cmd


def consume(stamp):
    require(ROOT==Path('/app') and os.getpid()==2 and __debug__
            and sys.orig_argv==PYTHON+['worker',stamp],LOCAL)
    auth = json.loads(Path('/run/activation.json').read_bytes())
    validate(auth,time.time(),auth['host'])
    require(auth['issuer']==os.getuid() and auth['pins']==sha(ROOT/'demo/presentation.sha256'),LOCAL)
    with socket.socket(fileno=os.dup(0)) as channel:
        channel.settimeout(10)
        require(peer(channel,auth['issuer'])==0,LOCAL)
        require(os.getuid() not in (0,1000) and not os.isatty(0),LOCAL)
        r = packet(channel)
        require(r['authority']==digest(auth) and all(r[k]==auth[k] for k in
                ('candidate','amendment','canonical','source','image','expires','issuer','model'))
                and digest(r)==stamp and r['issuer']==os.getuid() and r['model']==MODEL
                and r['target'] in auth['targets'] and 0<=time.time()-r['issued']<15
                and r['issued']<r['expires'] and time.time()<r['expires']
                and r['source']==sources() and r['profile']==PROFILE and r['capacity']==1
                and re.fullmatch('pf03-[0-9a-f]{32}',r['id'])
                and digest(sorted(os.environ.items()))==r['env'],LOCAL)
        scene = catalog()[r['scene']]
        layout(scene)
        require(Path.cwd()==RUNS/r['id']/'research/gazebo_lite'/scene.key and
                r['seed']==scene.seed and r['world']==scene.world and
                r['epoch']==(scene.epoch if r['target']=='3d' else 1),LOCAL)
        isolated(r['id'],r['host'])
        dependencies(r['target'],Path('/'))
        expected = json.loads((ROOT/'demo/inputs.json').read_bytes())
        require(r['inputs']==(expected[scene.key] if r['target']=='3d' else {}),LOCAL)
        for name,value in r['inputs'].items():
            require(os.statvfs(name).f_flag & os.ST_RDONLY,LOCAL)
            verify(Path(name),value)
        send(channel,dict(ready=stamp))
        require(packet(channel)==dict(consumed=stamp),LOCAL)
    with open('/dev/null','rb') as null:
        os.dup2(null.fileno(),0)
    return r,scene
