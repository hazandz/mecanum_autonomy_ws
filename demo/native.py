"""Ghép phiên lịch sử với observer gz-gui. Không có lệnh chuyển động từ GUI."""
import json
import math
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time

from .data import Frame, LITE, PPO, ROOT, require
from .episode import atomic
from .lite import PLUGINS, VENDOR, change, server
from .permission import dependencies, installed, write
from .session import isolation
from .world import beams, solids


def prepare(folder, scene, image=None):
    # Tạo trên phía issuer, đường dẫn đích luôn thuộc ảnh đã ghim.
    files = {}
    for k in dependencies('3d',image):
        path = installed(k) if image is None else Path('/')/Path(k).relative_to(image)
        files[path.name] = path
    app = Path('/app')
    root = folder.parent
    (root.parent/'ppo2d').symlink_to(app/PPO.relative_to(ROOT))
    for p in [LITE/'panel', LITE/'profile.json', *LITE.glob('*.py')]:
        (root/p.name).symlink_to(app/p.relative_to(ROOT))
    source = LITE/'session'
    ref = json.loads((LITE/'cases.json').read_bytes())[int(scene.key[2:])]
    require(ref['id']==scene.key and ref['seed']==scene.seed, 'Sai cảnh')
    for key in ('case','bias','seed'):
        write(folder/(key+'.json'),ref[key])
    # Dùng hình học từ nguồn đã ghim, không mở kho trace của host.
    for name, src in [('boxes.sdf', LITE/'worlds'/scene.world), ('model.urdf',source/'model.urdf')]:
        body = src.read_text()
        body = re.sub(r'filename="([^/]+\.so)"',lambda m:f'filename="{files[m[1]]}"',body)
        body = body.replace('package://ROBOT_URDF_final_description/',
                            (app/'ros2_ws/src/ROBOT_URDF_final_description').as_uri()+'/')
        (folder/name).write_text(body)
    for name in ('mode','model','scenes.json','obs.inc','observe.inc','launch.inc','control.inc'):
        (folder/name).write_bytes((source/name).read_bytes())
    (folder/'presentation.config').write_bytes((ROOT/'demo/presentation.config').read_bytes())
    base = (source/'base.inc').read_text()
    base = change(base, ' log(name,shlex.join(args))',
                  " if name in ('create','bridge','rsp'):\n"
                  "  args+=('--ros-args','-r','__ns:='+os.environ['ROS_NAMESPACE'])\n"
                  " log(name,shlex.join(args))")
    base = change(base, "node=rclpy.create_node('b23_suite_observer')",
                  "node=rclpy.create_node('b23_suite_observer',namespace=os.environ['ROS_NAMESPACE'])")
    (folder/'base.inc').write_text(base)
    close = change((source/'close.inc').read_text(), "part==cg.name[:-8] and part.startswith('b23-lite-b2edc5a8-')",
                   "cg.name==part+'.scope' and part==display.r['id']")
    # PID 1 trong namespace là init của bubblewrap.
    close = change(close, "if Path('/proc/'+x+'/comm').exists()", "if int(x)>1 and Path('/proc/'+x+'/comm').exists()")
    (folder/'close.inc').write_text(close)
    exp = change((source/'experiment.inc').read_text(),'  target=infer(z,t)',
                 '  display.show(globals(),t,z)\n  display.pace()\n  target=infer(z,t)')
    exp += '\ndisplay.end(globals())\n'
    (folder/'experiment.inc').write_text(exp)
    # So với bản nguồn PF02 chỉ đọc. Không gọi entry hay guard của job cũ.
    live = (source/'live.py').read_text().split('\n',1)[1]
    live = change(live, " batch=Path('batch').exists()", " assert not Path('batch').exists()\n batch=False")
    live = change(live,' pub=gz.advertise',' display.start(wait)\n pub=gz.advertise')
    live = change(live,' health()\n now=', ' health()\n display.check()\n now=')
    live = change(live," Path('closing').touch()", " Path('closing').touch()\n display.finish()")
    live = "display.check_entry()\n"+live
    (folder/'runner.inc').write_text(live)
    for name in ('runner.inc','experiment.inc','base.inc','control.inc','obs.inc','observe.inc'):
        compile((folder/name).read_bytes(),name,'exec')
    for name in ('launch.inc','close.inc'):
        compile('if True:\n'+(folder/name).read_text(),name,'exec')
    return sorted(p for p in files.values() if p.parent==Path('/opt/pins'))


class Display:
    def __init__(self, episode):
        self.e, self.r = episode,episode.r
        self.gui = self.screen = None
        self.last_check = 0
        self.result = None
        self.rc = None

    def check_entry(self):
        require(json.loads(Path('entered.json').read_bytes())['target']=='3d'
                and os.getppid()==2 and os.environ['GZ_PARTITION']==self.r['id'],
                'Không thuộc phiên Gazebo')
        self.e.check_resources('entry')

    def start(self, wait):
        from .observer import plugins
        part = self.r['id']
        self.cg = isolation(part)
        self.server = server(self.cg,part)
        expected = {PLUGINS/f'lib{p}.so' for p in ('MinimalScene','TransportSceneManager')}
        binary, = [p for p in dependencies('3d',Path('/')) if p.endswith('/view')]
        # X riêng chỉ tồn tại trong /tmp của namespace, không mở TCP.
        import secrets
        import struct
        def field(data):
            return struct.pack('>H',len(data))+data
        auth = Path('/run/private.auth')
        with auth.open('xb') as stream:
            os.fchmod(stream.fileno(),0o600)
            stream.write(b'\xff\xff'+field(b'')+field(b'91')+field(b'MIT-MAGIC-COOKIE-1')
                         +field(secrets.token_bytes(16)))
        self.screen = sp.Popen(['/usr/bin/Xvfb',':91','-screen','0','816x816x24',
                                '-nolisten','tcp','-auth',str(auth)],stdin=sp.DEVNULL)
        wait(lambda:Path('/tmp/.X11-unix/X91').is_socket(),4)
        require(self.screen.poll() is None,'Mất X riêng')
        env = dict(os.environ, DISPLAY=':91',XAUTHORITY=str(auth),HOME=str(Path.cwd()/'gui'),
                   GZ_GUI_PLUGIN_PATH=str(PLUGINS), GZ_CONFIG_PATH=str(VENDOR/'gz_gui_vendor/share/gz'))
        write(Path('observer.json'),dict(pid=os.getpid(),server=int(self.server.name),partition=part))
        with open('gui.log','xb') as log:
            self.gui = sp.Popen([binary], cwd='gui', env=env, stdout=log, stderr=sp.STDOUT)
        def ready():
            require(self.gui.poll() is None and plugins(self.gui.pid)<=expected,'GUI hoặc plugin lỗi')
            return (plugins(self.gui.pid)==expected and Path('gui.pulse').exists()
                    and 'Ánh sáng cục bộ' in Path('gui.log').read_text(errors='replace'))
        wait(ready, 12)
        maps = (self.server/'maps').read_text()
        for name in re.findall(r'filename="(/[^"]+\.so)"',Path('boxes.sdf').read_text()+Path('model.urdf').read_text()):
            require(name in maps,'Sai thư viện server '+Path(name).name)

    def check(self):
        require(self.screen.poll() is None and self.gui.poll() is None and time.time()-Path('gui.pulse').stat().st_mtime<2,
                'Mất GUI Gazebo')
        if time.monotonic()-self.last_check > .5:
            from .observer import plugins
            expected = {PLUGINS/f'lib{p}.so' for p in ('MinimalScene','TransportSceneManager')}
            require(plugins(self.gui.pid)==expected and isolation(self.r['id'])==self.cg
                    and self.server==server(self.cg,self.r['id']), 'Sai server hoặc observer')
            self.last_check = time.monotonic()
        self.e.check_resources('gazebo')

    def pace(self):
        self.e.pace()
        self.check()

    def show(self, ctx, t, z, final=False, contacts=None):
        g = ctx['odoms']['gt'][t].pose.pose
        q = g.orientation
        p = g.position
        yaw = math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))
        policy_boundary = not final or t == self.e.last+100_000_000
        rays = (tuple(v if math.isfinite(v) else None for v in ctx['raw'][t].ranges)
                if policy_boundary else (None,)*360)
        require(len(rays)==360,'Thiếu tia')
        _, stamp, issued = ctx['issued']
        state = 'Đang đo giữ' if ctx['success'] else 'Tiếp cận'
        if final:
            state = 'Va chạm' if ctx['hit'] else 'Kết thúc'
        f = Frame(ctx['epoch'],t,(p.x,p.y,yaw),math.dist((p.x,p.y),self.e.scene.goal),
                  ctx['readfk'](t),ctx['L'].velocity(issued),stamp,rays,
                  state, hit=ctx['hit'] if final else None,
                  xyz_q=(p.x,p.y,p.z,q.x,q.y,q.z,q.w),observation=tuple(map(float,z)))
        if final:
            self.e.terminal(f, reason=ctx['reason'], contacts=contacts)
            self.e.path.append(f.pose[:2])
        else:
            self.e.frame(f)
        origin, pts, good, _ = beams(f,solids(self.e.scene))
        atomic('marks.json',dict(ns=t, start=self.e.scene.start,goal=self.e.scene.goal,
               origin=origin.tolist(), rays=pts[good].tolist(),path=self.e.path))

    def end(self, ctx):
        require(not ctx['fault'],'Dữ liệu LITE không hợp lệ')
        t = ctx['finish']
        gap = t-self.e.last
        require(gap in range(20_000_000,100_000_001,20_000_000)
                and ctx['hit']==(ctx['reason']=='collision')
                and (ctx['hit'] or gap==100_000_000), 'Sai biên cuối LITE')
        contacts = [dict(ns=k,pairs=pairs) for k in (t-10_000_000,t)
                    if (pairs:=ctx['collision'](k))]
        require(bool(contacts)==ctx['hit'], 'Sai vết va chạm')
        self.show(ctx,t,(),final=True,contacts=contacts)
        pos = ctx['state_at'](t)[0]
        t5 = ctx['success']
        hold = self.hold(ctx)
        self.result = dict(reason=ctx['reason'],ns=t,hit=ctx['hit'],contacts=contacts,t5_ns=t5,hold_motion=hold,
                           origin=ctx.get('origin'),hold=None,
                           distance=math.dist(pos,self.e.scene.goal))

    def hold(self,ctx):
        t,t5 = ctx['finish'],ctx['success']
        hold = False
        if t5 and not ctx['hit'] and t-t5==3_000_000_000:
            initial = ctx['state_at'](t5)[0]
            hold = all(math.dist(p,self.e.scene.goal)<=.05 and math.dist(p,initial)<=.01
                       and v<=.01 and w<=.02 for p,v,w in
                       (ctx['state_at'](k) for k in range(t5,t+1,10_000_000)))
        return hold

    def finish(self):
        if self.gui is not None:
            try:
                self.rc = self.gui.wait(timeout=3)
            except sp.TimeoutExpired:
                self.gui.kill()
                self.rc = self.gui.wait(timeout=1)
        if self.screen is not None:
            if self.screen.poll() is not None:
                self.rc = -1
                return
            self.screen.terminate()
            try:
                self.screen.wait(timeout=1)
            except sp.TimeoutExpired:
                self.screen.kill()
                self.screen.wait(timeout=1)
                self.rc = -1


def confirm_hold(result, rows):
    # score.py.src yêu cầu mọi đoạn và mối nối sạch, không chỉ 301 mẫu cuối.
    import itertools
    require(result['reason']=='goal' and not result['hit'] and result['t5_ns']>0
            and result['ns']-result['t5_ns']==3_000_000_000
            and result['origin']<result['t5_ns'] and type(result['hold_motion']) is bool,
            'Thiếu mốc giữ')
    ticks = range(result['origin']+10**7,result['ns']+1,10**7)
    for t,row in itertools.zip_longest(ticks,rows):
        require(t and row and int(row['t'])==t and row['join']==row['segment']=='clear'
                and row['ecm']=='[]','Vết va chạm thiếu, chưa rõ hoặc không sạch')
    return dict(result,hold=result['hold_motion'],sweep='clear')


def run_lite(episode):
    from .episode import Episode, Halt
    require(type(episode) is Episode,'Cần phiên trình diễn')
    episode.confirm('3d',episode.scene)
    raw = sp.check_output(['/bin/bash','-ec','source /opt/ros/jazzy/setup.bash; env -0'])
    env = dict(s.split('=',1) for s in raw.decode().split('\0') if s)
    require(all(env[k]==os.environ[k] for k in ('GZ_PARTITION','GZ_IP','ROS_DOMAIN_ID',
            'ROS_NAMESPACE','ROS_AUTOMATIC_DISCOVERY_RANGE')), 'Sai môi trường Jazzy')
    os.environ.update(env)
    sys.path.insert(0,'/opt/ros/jazzy/lib/python3.12/site-packages')
    display = Display(episode)
    runner = Path('runner.inc')
    ctx = dict(__file__=str(Path.cwd()/runner),__name__='__main__',display=display)
    # Tiến trình cha giám sát nhịp. Các tiến trình con thuộc namespace riêng.
    os.environ['MONITOR']=str(os.getpid())
    atomic('pulse',time.monotonic())
    pid = os.fork()
    if not pid:
        try:
            try:
                exec(compile(runner.read_bytes(),str(runner),'exec'),ctx)
                require(display.result and display.rc==0, 'GUI thoát lỗi hoặc thiếu kết quả')
                result = display.result
            except Halt as exc:
                require(display.rc==0,'Lỗi khi đóng')
                result = dict(reason=str(exc),ns=episode.last)
            write(Path('lite.json'),result)
        except BaseException:
            import traceback
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    try:
        while True:
            done,status = os.waitpid(pid,os.WNOHANG)
            if done:
                pid = None
                require(status==0,'Lỗi phiên Gazebo, xem session.log')
                result = json.loads(Path('lite.json').read_bytes())
                if result['reason']=='goal':
                    import csv
                    # Chỉ đọc dữ liệu phiên vừa đóng trong cùng sandbox, dùng bộ kiểm gốc.
                    sp.run([sys.executable,'-B','-P',str(LITE/'panel/contact.py.src'),str(Path.cwd())],
                           check=True,timeout=90,stdin=sp.DEVNULL)
                    with Path('sweep.csv').open() as f:
                        result = confirm_hold(result,csv.DictReader(f))
                return result
            episode.check_resources('monitor')
            control = json.loads(Path('/run/ui/control.json').read_bytes())
            require(0<=time.monotonic()-control['mono']<2,'Giao diện bị gián đoạn')
            atomic('pulse',time.monotonic())
            time.sleep(.1)
    finally:
        if pid is not None:
            reap(pid)


def reap(pid):
    # Chỉ PID con chưa wait, không có cơ hội tái sử dụng trước khi thu hồi.
    import signal
    for sig in (signal.SIGTERM,signal.SIGKILL):
        if os.waitpid(pid,os.WNOHANG)[0]:
            return
        os.kill(pid,sig)
        end = time.monotonic()+.6
        while time.monotonic()<end:
            if os.waitpid(pid,os.WNOHANG)[0]:
                return
            time.sleep(.02)
    raise TimeoutError('Chưa thu hồi con, phải khóa scope')
