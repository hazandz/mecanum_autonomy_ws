"""Tiến trình cấp lượt do quản trị viên vận hành bằng UID riêng, không có quyền root."""
import json
import os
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


def reserve(ledger, nonce, part):
    # Ghi trước khi tạo bất cứ tiến trình nào. Mất issuer thì giữ khóa qua khởi động lại.
    require(re.fullmatch('[0-9a-f]{32}',nonce) and re.fullmatch('pf03-[0-9a-f]{32}',part),LOCAL)
    for old in ledger.iterdir():
        if old.suffix!='.start':
            continue
        require(old.with_suffix('.empty').is_file() and
                (old.with_suffix('.ok').is_file() or (ADMIN/'review'/old.stem).is_file()),
                'Còn scope hoặc lỗi chưa kiểm')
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


def request(q, r, now, argv):
    require(set(q)=={'target','scene','authority','nonce','requested'}
            and q['target'] in TARGETS and q['scene'] in PRESETS
            and argv==PYTHON+[q['target']] and q['authority']==digest(r)
            and 0<=now-q['requested']<3 and re.fullmatch('[0-9a-f]{32}',q['nonce']),LOCAL)


def desktop(pid):
    # Phiên đồ họa đang hoạt động của người vận hành tại chỗ.
    session = sp.check_output(['/usr/bin/loginctl','show-user','1000','-p','Display','--value'],
                              timeout=2,text=True).strip()
    require(re.fullmatch('[a-zA-Z0-9]+',session),LOCAL)
    output = sp.check_output(['/usr/bin/loginctl','show-session',session,'-p','Remote','-p','Active',
                              '-p','Type','-p','User'],timeout=2,text=True)
    fields = dict(s.split('=',1) for s in output.splitlines())
    require(fields['Active']=='yes' and fields['Remote']=='no' and fields['User']=='1000'
            and fields['Type'] in ('x11','wayland'),LOCAL)
    proc = Path('/proc')/str(pid)
    require(('session-'+session+'.scope') in (proc/'cgroup').read_text().strip().split('/'),LOCAL)
    return (proc/'cmdline').read_bytes().decode().strip('\0').split('\0')


def supervise(sock, scope, part, controls, check, started):
    last = started
    limit = started+1770
    seq = -1
    while scope.proc.poll() is None:
        check()
        now = time.monotonic()
        require(now<limit and now-last<2,'Quá hạn hoặc mất nhịp')
        if not select.select([sock],[],[],.08)[0]:
            continue
        c = packet(sock)
        require(set(c)=={'id','state','speed','seq','mono'} and c['id']==part
                and c['state'] in ('play','pause','stop','reset') and c['speed'] in Player.speeds
                and type(c['seq']) is int and c['seq']>=seq and 0<=time.monotonic()-c['mono']<2
                and c['mono']>last, 'Sai nhịp desktop')
        last,seq = c['mono'],c['seq']
        if c['state'] in ('stop','reset'):
            limit = min(limit,now+15)
        atomic(controls/'control.json',c)
    check()
    require(scope.proc.returncode==0,'Worker lỗi')


def admit(sock, scope, channel, r, b, controls):
    stamp = digest(b)
    channel.settimeout(8)
    send(channel,b)
    require(packet(channel)==dict(ready=stamp) and receipt()==r and
            0<=time.time()-b['issued']<15 and not scope.empty(),LOCAL)
    durable(LEDGER/(b['id']+'.consumed'),dict(binding=stamp,time=time.time(),scope=scope.inode))
    begin = time.monotonic()
    send(sock,b)
    require(select.select([sock],[],[],1.8)[0] and receipt()==r,LOCAL)
    first = packet(sock)
    require(first['id']==b['id'] and first['state']=='play' and first['seq']==0
            and first['speed'] in Player.speeds and begin<first['mono']<=time.monotonic()
            and set(first)=={'id','state','seq','speed','mono'},LOCAL)
    atomic(controls/'control.json',first)
    send(channel,dict(consumed=stamp))
    def check():
        require(receipt()==r,LOCAL)
    supervise(sock,scope,b['id'],controls,check,first['mono'])


def serve(sock):
    sock.settimeout(3)
    pid = peer(sock,1000)
    with lock(ADMIN/'capacity'):
        r = receipt()
        require(os.getuid()==r['issuer'],LOCAL)
        q = packet(sock)
        request(q,r,time.time(),desktop(pid))
        target = q['target']
        scene = catalog()[q['scene']]
        layout(scene)
        preflight(r)
        m = resources((3000 if target=='3d' else 900)*MIB)
        require(peer(sock,1000)==pid and desktop(pid)==PYTHON+[target] and receipt()==r,LOCAL)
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
                 source=r['source'],candidate=r['candidate'],amendment=r['amendment'],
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
                admit(sock,scope,parent,r,b,controls)
            finally:
                rc = scope.close()
                durable(LEDGER/(part+'.empty'),dict(events=scope.events,rc=rc,time=time.time()))
        require(rc==0 and receipt()==r,LOCAL)
        durable(LEDGER/(part+'.ok'),dict(binding=digest(b)))
        send(sock,dict(exit=0,id=part))


def main():
    require(__debug__ and os.getuid()==receipt()['issuer'],LOCAL)
    os.umask(0o027)
    from .permission import protected
    protected(ADMIN/'capacity')
    for p in (RUNS, LEDGER, SOCK.parent):
        require(p.resolve()==p and p.stat().st_uid==os.getuid() and not p.stat().st_mode & 0o022,LOCAL)
    with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as listener:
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
