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
from .lite import H, SOURCE, PLUGINS, VENDOR, change, originals, server
from .permission import dependencies, write
from .session import isolation
from .world import beams, solids


def prepare(folder, scene):
    originals()
    files = {Path(k).name:Path(k) for k in dependencies('3d')}
    root = folder.parent
    (root.parent/'ppo2d').symlink_to(PPO)
    for p in [LITE/'panel', LITE/'profile.json', *LITE.glob('*.py')]:
        (root/p.name).symlink_to(p)
    source = LITE/'session'
    ref = json.loads((LITE/'cases.json').read_bytes())[int(scene.key[2:])]
    require(ref['id']==scene.key and ref['seed']==scene.seed, 'Sai cảnh')
    for key in ('case','bias','seed'):
        write(folder/(key+'.json'),ref[key])
    # Kiểm hình học sau khi giải đường dẫn binary theo bản FINAL48.
    for name, src in [('boxes.sdf', LITE/'worlds'/scene.world), ('model.urdf',source/'model.urdf')]:
        original = (H/scene.key/name).read_text()
        body = re.sub(r'filename="/[^"]+/([^/]+\.so)"',r'filename="\1"',original)
        body = re.sub('file://[^"]+/meshes/','package://ROBOT_URDF_final_description/meshes/',body)
        require(body.strip()==src.read_text().strip(), 'Lệch hình học FINAL48')
        body = re.sub(r'filename="([^/]+\.so)"',lambda m:f'filename="{files[m[1]]}"',body)
        body = body.replace('package://ROBOT_URDF_final_description/',
                            (ROOT/'ros2_ws/src/ROBOT_URDF_final_description').as_uri()+'/')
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
    live = change((SOURCE/'live.py').read_text(), "'/home/hazan/codex-artifacts/PPO/YIELD/M39/candidate'",
                  "str(Path.cwd().parents[1]/'ppo2d')")
    require(live == (source/'live.py').read_text().split('\n',1)[1], 'Sai runner')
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
    return sorted(p for p in files.values() if str(p).startswith('/home/hazan/codex-artifacts/'))


class Display:
    def __init__(self, episode):
        self.e, self.r = episode,episode.r
        self.gui = None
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
        binary, = [p for p in dependencies('3d') if p.endswith('/view')]
        env = dict(os.environ, HOME=str(Path.cwd()/'gui'),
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
        require(self.gui.poll() is None and time.time()-Path('gui.pulse').stat().st_mtime<2,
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

    def show(self, ctx, t, z, final=False):
        g = ctx['odoms']['gt'][t].pose.pose
        q = g.orientation
        p = g.position
        yaw = math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))
        rays = tuple(v if math.isfinite(v) else None for v in ctx['raw'][t].ranges)
        require(len(rays)==360,'Thiếu tia')
        _, stamp, issued = ctx['issued']
        state = 'Giữ sau T5' if ctx['success'] else 'Tiếp cận'
        if final:
            state = 'Kết thúc'
        f = Frame(ctx['epoch'],t,(p.x,p.y,yaw),math.dist((p.x,p.y),self.e.scene.goal),
                  ctx['readfk'](t),ctx['L'].velocity(issued),stamp,rays,
                  state, hit=ctx['hit'] if final else None,
                  xyz_q=(p.x,p.y,p.z,q.x,q.y,q.z,q.w),observation=tuple(map(float,z)))
        self.e.frame(f)
        origin, pts, good, _ = beams(f,solids(self.e.scene))
        atomic('marks.json',dict(ns=t, start=self.e.scene.start,goal=self.e.scene.goal,
               origin=origin.tolist(), rays=pts[good].tolist(),path=self.e.path))

    def end(self, ctx):
        require(not ctx['fault'],'Dữ liệu LITE không hợp lệ')
        t = ctx['finish']
        if t == self.e.last+100_000_000:
            self.show(ctx,t,(),final=True)
        pos = ctx['state_at'](t)[0]
        t5 = ctx['success']
        hold = False
        if t5 and not ctx['hit'] and t-t5==3_000_000_000:
            initial = ctx['state_at'](t5)[0]
            hold = all(math.dist(p,self.e.scene.goal)<=.05 and math.dist(p,initial)<=.01
                       and v<=.01 and w<=.02 for p,v,w in
                       (ctx['state_at'](k) for k in range(t5,t+1,10_000_000)))
        self.result = dict(reason=ctx['reason'],ns=t,hit=ctx['hit'],t5_ns=t5,hold=hold,
                           distance=math.dist(pos,self.e.scene.goal))

    def finish(self):
        if self.gui is not None:
            try:
                self.rc = self.gui.wait(timeout=3)
            except sp.TimeoutExpired:
                self.gui.kill()
                self.rc = self.gui.wait()


def run_lite(episode):
    from .episode import Episode, Halt
    require(type(episode) is Episode,'Cần phiên trình diễn')
    episode.confirm('3d',episode.scene)
    from .data import verify
    sys.path.insert(0,'/opt/ros/jazzy/lib/python3.12/site-packages')
    display = Display(episode)
    runner = Path('runner.inc')
    verify(runner,episode.r['files'][runner.name])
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
    while True:
        done,status = os.waitpid(pid,os.WNOHANG)
        if done:
            require(status==0,'Lỗi phiên Gazebo, xem session.log')
            return json.loads(Path('lite.json').read_bytes())
        episode.check_resources('monitor')
        control = json.loads(Path('control.json').read_bytes())
        require(0<=time.monotonic()-control['mono']<2,'Giao diện bị gián đoạn')
        atomic('pulse',time.monotonic())
        time.sleep(.1)
