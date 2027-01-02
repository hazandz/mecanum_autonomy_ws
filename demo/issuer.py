"""Tiến trình cấp lượt do quản trị viên vận hành bằng UID riêng, không có quyền root."""
import json
import os
import struct
from contextlib import contextmanager
from pathlib import Path
import re
import secrets
import select
import socket
import subprocess as sp
import time

from .control import Player
from .data import catalog, require
from .episode import atomic
from .permission import (ADMIN, AUTH, IMAGE, LOCAL, MODEL, PRESETS, PROFILE, PYTHON, RUNS, SOCK,
                         TARGETS, digest, layout, lock, namespaces, packet, peer, preflight,
                         receipt, sandbox, send, write)
from .session import MIB, resources, sha

LEDGER = ADMIN/'ledger'


def durable(path, obj):
    write(path,obj)
    fd = os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def finished(old):
    from .permission import protected
    part = old.stem
    start = json.loads(old.read_bytes())
    end = old.with_suffix('.empty')
    require(end.is_file() and not end.is_symlink(),'Chưa có chứng cứ dọn scope')
    empty = json.loads(end.read_bytes())
    require(empty['id']==part and empty['events'][-1]=='empty'
            and empty['start']==sha(old) and start['time']<=empty['time']
            and json.loads((old.parent/start['nonce']).read_bytes())==dict(id=part),LOCAL)
    ok = old.with_suffix('.ok')
    if not ok.is_file():
        review = ADMIN/'review'/part
        require(review.is_file(),'Cần rà soát lỗi')
        protected(review)
        require(json.loads(review.read_bytes())==dict(id=part,empty=sha(end),
                disposition='REVIEWED_CLOSED'),LOCAL)
        return
    grant = old.with_suffix('.consumed')
    consumed = json.loads(grant.read_bytes())
    accepted = json.loads(ok.read_bytes())
    require(not grant.is_symlink() and not ok.is_symlink() and empty['rc']==0
            and empty['events']==['empty'] and empty['scope']==consumed['scope']
            and start['time']<=consumed['time']<=empty['time']
            and consumed['binding']==empty['binding']==accepted['binding']
            and accepted['consumed']==sha(grant) and accepted['empty']==sha(end)
            and re.fullmatch('[0-9a-f]{64}',accepted['result']),LOCAL)


def reserve(ledger, nonce, part):
    # Ghi trước khi tạo bất cứ tiến trình nào. Mất issuer thì giữ khóa qua khởi động lại.
    require(re.fullmatch('[0-9a-f]{32}',nonce) and re.fullmatch('pf03-[0-9a-f]{32}',part),LOCAL)
    for old in ledger.iterdir():
        if old.suffix!='.start':
            continue
        finished(old)
    durable(ledger/nonce,dict(id=part))
    durable(ledger/(part+'.start'),dict(time=time.time(),nonce=nonce))


class Scope:
    def __init__(self, part):
        require(re.fullmatch('pf03-[0-9a-f]{32}',part),'Sai tên scope')
        uid = os.getuid()
        self.unit = part+'.scope'
        self.cg = Path(f'/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/app.slice')/self.unit
        self.events = []
        self.proc = None
        self.inode = None

    def start(self, cmd, stdin, log, head):
        require(not self.cg.exists() and self.proc is None,LOCAL)
        args = ['/usr/bin/systemd-run','--user','--scope','--slice=app.slice','--unit='+self.unit,
                '-p','MemoryMax='+str(head//4096*4096),'-p','MemorySwapMax=0',
                '-p','RuntimeMaxSec=1800','/usr/bin/nice','-n','12']
        self.proc = sp.Popen(args+cmd,stdin=stdin,stdout=log,stderr=sp.STDOUT,close_fds=True)
        deadline = time.monotonic()+4
        while not self.cg.exists():
            require(self.proc.poll() is None and time.monotonic()<deadline,'Thiếu scope')
            time.sleep(.01)
        self.inode = self.cg.stat().st_ino
        while str(self.proc.pid) not in (self.cg/'cgroup.procs').read_text().split():
            require(self.proc.poll() is None and time.monotonic()<deadline,'PID ngoài scope')
            time.sleep(.005)

    def empty(self):
        try:
            st = self.cg.stat()
            require(st.st_ino==self.inode, 'Scope khác')
            events = dict(s.split() for s in (self.cg/'cgroup.events').read_text().splitlines())
            return events['populated']=='0'
        except FileNotFoundError:
            return not self.cg.exists()

    def close(self):
        # Không nhắm tên chương trình, nhóm của terminal hoặc PID lấy từ log.
        require(self.proc is not None and self.inode is not None,'Chưa nhận diện scope')
        for sig in ('TERM','KILL'):
            if self.proc.poll() is not None and self.empty():
                break
            if not self.empty():
                self.events.append(sig)
                sp.run(['/usr/bin/systemctl','--user','kill','--kill-whom=all','--signal='+sig,
                        self.unit],timeout=2,check=False)
            end = time.monotonic()+1
            while time.monotonic()<end and (self.proc.poll() is None or not self.empty()):
                time.sleep(.025)
        require(self.proc.poll() is not None and self.empty(),'Chưa chứng minh hết tiến trình')
        self.events.append('empty')
        return self.proc.returncode


def environment(part, folder):
    return dict(HOME=str(folder/'home'),LANG='C.UTF-8',PATH='/usr/bin:/bin',
                PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',
                LP_NUM_THREADS='2',LIBGL_ALWAYS_SOFTWARE='1',QT_QPA_PLATFORM='xcb',
                QT_X11_NO_MITSHM='1',ROS_LOG_DIR=str(folder/'logs'),GZ_PARTITION=part,
                GZ_IP='127.0.0.1',ROS_DOMAIN_ID=str(secrets.randbelow(101)+1),
                ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST',ROS_NAMESPACE='/sim/'+part.replace('-','_'))


def request(q, r, now):
    # Chỉ nhận lựa chọn trong danh sách. Không nhận đường dẫn, lệnh, môi trường hoặc seed.
    require(set(q)=={'target','scene','authority','nonce','requested'}
            and q['target'] in TARGETS and q['target'] in r['targets'] and q['scene'] in PRESETS
            and q['authority']==digest(r) and type(q['requested']) in (int,float)
            and 0<=now-q['requested']<3 and re.fullmatch('[0-9a-f]{32}',q['nonce']),LOCAL)
    scene = catalog()[q['scene']]
    layout(scene)
    return q['target'],scene


def local_session(session, fields, cgroup):
    scope = 'session-'+session+'.scope'
    require(re.fullmatch('[a-zA-Z0-9]+',session) and fields['Scope']==scope
            and fields['Active']=='yes' and fields['Remote']=='no' and fields['User']=='1000'
            and fields['LockedHint']=='no' and fields['Seat']=='seat0' and fields['Class']=='user'
            and fields['State']=='active' and fields['Type'] in ('x11','wayland')
            and cgroup.strip()=='0::/user.slice/user-1000.slice/'+scope,LOCAL)


def desktop(pid):
    session = sp.check_output(['/usr/bin/loginctl','show-user','1000','-p','Display','--value'],
                              timeout=1,text=True).strip()
    require(re.fullmatch('[a-zA-Z0-9]+',session),LOCAL)
    props = ('Remote','Active','Type','User','Scope','Seat','Class','State','LockedHint')
    output = sp.check_output(['/usr/bin/loginctl','show-session',session,
                              *['--property='+name for name in props]],timeout=1,text=True)
    fields = dict(s.split('=',1) for s in output.splitlines())
    local_session(session,fields,(Path('/proc')/str(pid)/'cgroup').read_text())
    return session


@contextmanager
def connected(sock):
    # SO_PEERPIDFD của Linux gắn với peer khi kết nối, không mở lại PID theo số.
    require(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)==1,LOCAL)
    fd, = struct.unpack('i',sock.getsockopt(socket.SOL_SOCKET,77,4))
    try:
        os.set_inheritable(fd,False)
        pid = peer(sock,1000)
        require(pid>0 and not select.select([fd],[],[],0)[0],LOCAL)
        session = desktop(pid)
        def check():
            require(not select.select([fd],[],[],0)[0] and desktop(pid)==session
                    and not select.select([fd],[],[],0)[0],LOCAL)
        check()
        yield check
    finally:
        os.close(fd)


def supervise(sock, scope, part, controls, check, started):
    last = started
    limit = started+1770
    seq = 0
    state = 'play'
    while scope.proc.poll() is None:
        check()
        now = time.monotonic()
        require(now<limit and now-last<2,'Quá hạn hoặc mất nhịp')
        if not select.select([sock],[],[],.08)[0]:
            continue
        c = packet(sock)
        require(set(c)=={'id','state','speed','seq','mono'} and c['id']==part
                and type(c['speed']) in (int,float) and c['state'] in ('play','pause','stop','reset') and c['speed'] in Player.speeds
                and type(c['seq']) is int and c['seq']>=seq and 0<=time.monotonic()-c['mono']<2
                and c['mono']>last, 'Sai nhịp desktop')
        require((c['seq']>seq or c['state']==state)
                and (state not in ('stop','reset') or state==c['state']), 'Không mở lại sau dừng')
        last,seq,state = c['mono'],c['seq'],c['state']
        if c['state'] in ('stop','reset'):
            limit = min(limit,now+15)
        atomic(controls/'control.json',c)
    check()
    require(scope.proc.returncode==0,'Worker lỗi')


def admit(sock, scope, channel, b, controls, check):
    stamp = digest(b)
    channel.settimeout(8)
    send(channel,b)
    require(packet(channel)==dict(ready=stamp) and
            0<=time.time()-b['issued']<15 and not scope.empty(),LOCAL)
    check()
    require(0<=time.time()-b['issued']<15 and not scope.empty(),LOCAL)
    durable(LEDGER/(b['id']+'.consumed'),dict(binding=stamp,time=time.time(),scope=scope.inode))
    begin = time.monotonic()
    send(sock,b)
    require(select.select([sock],[],[],1.8)[0],LOCAL)
    check()
    first = packet(sock)
    require(type(first['seq']) is int and type(first['speed']) in (int,float)
            and first['id']==b['id'] and first['state']=='play' and first['seq']==0
            and first['speed'] in Player.speeds and begin<first['mono']<=time.monotonic()
            and set(first)=={'id','state','seq','speed','mono'},LOCAL)
    atomic(controls/'control.json',first)
    require(0<=time.time()-b['issued']<15 and time.monotonic()-first['mono']<2,LOCAL)
    send(channel,dict(consumed=stamp))
    supervise(sock,scope,b['id'],controls,check,first['mono'])


def serve(sock):
    sock.settimeout(3)
    with lock(ADMIN/'capacity'), connected(sock) as active:
        r = receipt()
        require(os.getuid()==r['issuer'],LOCAL)
        q = packet(sock)
        target,scene = request(q,r,time.time())
        preflight(r,target)
        m = resources((3000 if target=='3d' else 900)*MIB)

        def check():
            active()
            require(receipt()==r,LOCAL)

        check()
        part = 'pf03-'+secrets.token_hex(16)
        reserve(LEDGER,q['nonce'],part)
        root = RUNS/part
        folder = root/'research/gazebo_lite'/scene.key
        folder.mkdir(parents=True)
        controls = root/'controls'
        controls.mkdir()
        for name in ('home','logs','gui'):
            (folder/name).mkdir()
        if target=='3d':
            from .native import prepare
            prepare(folder,scene,IMAGE)
        inputs = {p.name:sha(p) for p in sorted(folder.iterdir()) if p.is_file()}
        expected = json.loads((IMAGE/'app/demo/inputs.json').read_bytes())
        require(inputs==(expected[scene.key] if target=='3d' else {}),LOCAL)
        env = environment(part,folder)
        cmd = sandbox(IMAGE,folder,controls,env)
        for name in inputs:
            cmd += ['--ro-bind',str(folder/name),str(folder/name)]
        cmd += ['--ro-bind',str(AUTH),'/run/activation.json']
        b = dict(id=part,inputs=inputs,profile=PROFILE,authority=digest(r),target=target,scene=scene.key,
                 issuer=r['issuer'],host=namespaces(),env=digest(sorted(env.items())),model=MODEL,
                 source=r['source'],candidate=r['candidate'],amendment=r['amendment'],canonical=r['canonical'],
                 image=r['image'],nonce=q['nonce'],world=scene.world,seed=scene.seed,
                 epoch=scene.epoch if target=='3d' else 1,capacity=1,issued=time.time(),
                 expires=r['expires'],domain=env['ROS_DOMAIN_ID'],cwd=str(folder))
        durable(root/'binding.json',b)
        scope = Scope(part)
        parent,child = socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with parent,child,(root/'session.log').open('xb') as log:
            try:
                scope.start(cmd+PYTHON[:-1]+['/app/demo/present.py','worker',digest(b)],child,log,m['head'])
                child.close()
                admit(sock,scope,parent,b,controls,check)
            finally:
                close_scope(scope,b)
        acknowledge(sock,scope,b,folder,check)


def close_scope(scope,b):
    part = b['id']
    rc = scope.close()
    durable(LEDGER/(part+'.empty'),dict(id=part,scope=scope.inode,binding=digest(b),
            start=sha(LEDGER/(part+'.start')),events=scope.events,rc=rc,time=time.time()))


def acknowledge(sock,scope,b,folder,check):
    part = b['id']
    check()
    require(scope.proc.returncode==0 and scope.events==['empty'] and scope.empty(),LOCAL)
    send(sock,dict(exit=0,id=part))
    # ACK chỉ đối chiếu byte với đầu kênh, không chứng minh có người đọc.
    end = time.monotonic()+3
    while True:
        require(time.monotonic()<end,LOCAL)
        ack = packet(sock)
        if 'result' in ack:
            break
        require(ack.get('id')==part and 'mono' in ack,LOCAL)
    check()
    result = folder/'result.json'
    require(time.monotonic()<end and result.is_file() and not result.is_symlink()
            and result.stat().st_size<=65536 and ack==dict(id=part,result=sha(result)),LOCAL)
    durable(LEDGER/(part+'.ok'),dict(binding=digest(b),result=ack['result'],
            consumed=sha(LEDGER/(part+'.consumed')),empty=sha(LEDGER/(part+'.empty'))))


def main():
    require(__debug__ and os.getuid()==receipt()['issuer'],LOCAL)
    os.umask(0o027)
    os.chdir(RUNS)  # Đo dung lượng vùng ghi, tránh statvfs trên SquashFS.
    from .permission import protected
    protected(ADMIN/'capacity')
    for p in (RUNS, LEDGER, SOCK.parent):
        require(p.resolve()==p and p.stat().st_uid==os.getuid() and not p.stat().st_mode & 0o022,LOCAL)
    with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        listener.bind(str(SOCK))
        SOCK.chmod(0o660)
        listener.listen(1)
        while True:
            conn,_ = listener.accept()
            with conn:
                try:
                    serve(conn)
                except Exception as exc:
                    print('Từ chối hoặc dừng phiên',type(exc).__name__,flush=True)


if __name__=='__main__':
    main()
