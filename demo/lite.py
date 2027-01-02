"""Phiên fk00. Chỉ tạo bản riêng sau khi đối chiếu nguồn FINAL48 và PF02."""
import csv
import difflib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time
from .backend import check_view, CONFIG
from .data import FINAL
from .session import (BASE, JOB, LITE, PPO, PYTHON, ROOT, MIB, catalog, isolation,
                      require, resources, sha, verify, write)

H = BASE.parents[2]/'LITE-3D-EVAL'/FINAL
SOURCE = H/'fk00'
MAP = BASE.parents[2]/'TAILFK48-FINAL-DELIVERY/b920350afe0ceca16a5fb5c80f71bfc7/SOURCE_MAP.csv'
VENDOR = Path('/opt/ros/jazzy/opt')
PLUGINS = VENDOR/'gz_gui_vendor/lib/gz-gui-8/plugins'
ALLOWED = {PLUGINS/('lib'+name+'.so') for name in
           ('MinimalScene','TransportSceneManager','InteractiveViewControl')}
GZ = VENDOR/'gz_tools_vendor/bin/gz'


def change(text, old, new):
    require(text.count(old) == 1, 'Không khớp nguồn cần nối')
    return text.replace(old, new)


def originals():
    verify(MAP, 'fa686bd34cc414f5ea51be5c551f07ec9238e8c085dcf66893d37f59c794a693')
    verify(SOURCE/'run.lock', '4856017c6bc781951bceeec10eacdf8bba9c186060bf75bb57285267804272a8')
    verify(H/'fresh.lock', '7845b9a1cbb907de74d10ce7ba16551dc4ddaee9ccca9737ca3a2dc04115f73f')
    verify(H/'actor_history.json', '4d87ac59c018725033a812715698238af1f81a1ed4f3b5cb293be3d2f0194614')
    with MAP.open() as f:
        mapped = {row['origin']:row['sha256'] for row in csv.DictReader(f)}
    files = {}
    for line in (SOURCE/'run.lock').read_text().splitlines():
        value, name = line.split()
        path = Path(name)
        require(path.parent == SOURCE and mapped.get(name, value) == value, 'Sai nguồn')
        verify(path, value)
        files[name] = value
    for name in ('guard.py','live.py','close.inc','budget.py','model.urdf','boxes.sdf'):
        require(str(SOURCE/name) in mapped, 'Thiếu SOURCE_MAP')
    native = {name:value for value,name in map(str.split,(H/'fresh.lock').read_text().splitlines())
              if name.startswith('/')}
    text = (SOURCE/'model.urdf').read_text()+(SOURCE/'boxes.sdf').read_text()
    libs = set(re.findall(r'filename="(/[^"]+\.so)"', text))
    meshes = set(re.findall(r'file://([^"]+\.stl)',text))
    require(len(libs) == len(meshes) == 7, 'Sai plugin hoặc mesh')
    for name in libs:
        verify(Path(name), native[name])
        files[name] = native[name]
    for name in meshes:
        value = sha(ROOT/'ros2_ws/src/ROBOT_URDF_final_description/meshes'/Path(name).name)
        verify(Path(name), value)
        files[name] = value
    return files


def prepare(folder, part, cpu):
    files = originals()
    check_view()
    scene = catalog()['fk00']
    case = json.loads((LITE/'cases.json').read_bytes())[0]
    require(scene.seed == 671200000 and scene.epoch == 501 and scene.world == '608838f457a0da03.sdf'
            and all(json.loads((SOURCE/(k+'.json')).read_bytes()) == case[k] for k in ('case','bias')),
            'Sai fk00')
    for path in [*ALLOWED, GZ, H/'actor_history.json', MAP,
                 VENDOR/'gz_sim_vendor/lib/libgz-sim8.so.8.11.0',
                 VENDOR/'gz_gui_vendor/lib/libgz-gui8.so.8.4.0']:
        files[str(path)] = sha(path)
    root = folder.parent
    (root.parent/'ppo2d').symlink_to(PPO)
    for p in [LITE/'panel', LITE/'profile.json', *LITE.glob('*.py'), H/'actor_history.json']:
        (root/p.name).symlink_to(p)
    diffs = []

    def adapt(path, body):
        diffs.extend(difflib.unified_diff(path.read_text().splitlines(True), body.splitlines(True),
                                          str(path), path.name))
        (folder/path.name).write_text(body)

    src = LITE/'native/StopAtPause.cc'
    adapt(src, change(src.read_text(), 'std::string(part).rfind("b23-lite-b2edc5a8-",0)!=0',
                      'std::string(part)!="'+part+'"'))
    build = """source /opt/ros/jazzy/setup.bash
export PKG_CONFIG_PATH=$(find /opt/ros/jazzy/opt -type d -name pkgconfig -printf "%p:")
nice -n 15 g++ -std=c++17 -O0 -g0 -fPIC -shared -Wl,-z,defs StopAtPause.cc -o StopAtPause.so $(pkg-config --cflags --libs gz-sim8 gz-plugin2-register gz-common5-events)"""
    client = ROOT/'demo/view.cc'
    files[str(client)] = sha(client)
    build += f'''
nice -n 15 g++ -std=c++17 -O0 -g0 -fPIC -DPF_CONFIG='"{CONFIG}"' -DPF_SHA='"{sha(CONFIG)}"' -DPF_PART='"{part}"' "{client}" -o view $(pkg-config --cflags --libs gz-gui8 gz-rendering8)'''
    (folder/'build.sh').write_text(build+'\n')
    with (folder/'compile.log').open('xb') as log:
        sp.run(['/bin/bash','-e','build.sh'], cwd=folder, check=True, stdout=log, stderr=sp.STDOUT)
    for name in ('base.inc','control.inc','obs.inc','observe.inc','scenes.json','mode','model',
                 'launch.inc','experiment.inc','case.json','bias.json','model.urdf'):
        src = SOURCE/name
        if name == 'experiment.inc':
            adapt(src, (LITE/'session'/name).read_text())
        else:
            (folder/name).write_bytes(src.read_bytes())
    src = SOURCE/'boxes.sdf'
    adapt(src, change(src.read_text(), str(H/'StopAtPause.so'), str(folder/'StopAtPause.so')))
    src = SOURCE/'close.inc'
    adapt(src, change(src.read_text(), "part==cg.name[:-8] and part.startswith('b23-lite-b2edc5a8-')",
                      f"cg.name==part+'.scope' and part=='{part}'"))
    src = SOURCE/'guard.py'
    guard = change(src.read_text(), "'.service'", "'.scope'")
    guard = change(guard, 'assert a==2*b', f'assert a=={cpu}*b')
    guard = change(guard, 'job=Path.cwd().parent.name', f'job={JOB!r}')
    guard = change(guard, "[sys.executable,'-u','live.py']", 'live_argv')
    guard = change(guard, " project(x,recent,mem,why)", " reserve(x,why)\n project(x,recent,mem,why)")
    adapt(src, guard)
    src = SOURCE/'budget.py'
    adapt(src, change(src.read_text(), 'goal=1.2+6150*.02',
                      "H['peak']+=768*1024**2\ngoal=1.2+6150*.02"))
    src = SOURCE/'live.py'
    live = change(src.read_text(), "'/home/hazan/codex-artifacts/PPO/YIELD/M39/candidate'",
                  "str(Path.cwd().parents[1]/'ppo2d')")
    require((LITE/'session/live.py').read_text().split('\n',1)[1] == live, 'Sai runner')
    live = change(live, ' pub=gz.advertise', ' viewer.start(wait,actor.pid)\n pub=gz.advertise')
    live = change(live, ' ctrl=sp.Popen', ' viewer.loaded()\n ctrl=sp.Popen')
    live = change(live, ' health()\n now=', ' health()\n viewer.check()\n now=')
    live = change(live, " Path('closing').touch()", " Path('closing').touch()\n viewer.finish()")
    live += '\nviewer.confirm()\n'
    # Phần thân cần đối tượng viewer từ tiến trình có receipt của monitor.
    adapt(src, 'viewer.authorized()\n'+live)
    (folder/'controlled.diff').write_text(''.join(diffs))
    for path in folder.iterdir():
        if path.is_file():
            files[str(path)] = sha(path)
            if path.suffix == '.py':
                compile(path.read_bytes(), str(path), 'exec')
    return files


def members(cg):
    return [Path('/proc')/pid for pid in (cg/'cgroup.procs').read_text().split()]


def server(cg, part):
    world = str(Path.cwd()/'boxes.sdf').encode()
    servers = []
    for p in members(cg):
        try:
            if (p/'comm').read_text().strip() == 'ruby' and world in (p/'cmdline').read_bytes():
                servers.append(p)
        except FileNotFoundError:
            continue
    p, = servers
    require(('GZ_PARTITION='+part).encode() in (p/'environ').read_bytes().split(b'\0')
            and os.readlink(p/'ns/net') == os.readlink('/proc/self/ns/net'), 'Sai server')
    return p


class Viewer:
    def __init__(self, cg, r, stamp):
        self.cg, self.r, self.stamp = cg, r, stamp
        self.proc = None
        self.rc = None

    def authorized(self):
        require(int(os.environ['MONITOR']) == os.getppid(), 'Thiếu monitor')

    def start(self, wait, actor):
        self.authorized()
        p = server(self.cg, self.r['id'])
        require(sum(b'/panel/actor.py' in (x/'cmdline').read_bytes() for x in members(self.cg)) == 1
                and Path('/proc',str(actor)) in members(self.cg), 'Sai actor')
        write(Path('server.json'), dict(server=int(p.name), actor=actor, runner=os.getpid(),
                                        net=os.readlink('/proc/self/ns/net')))
        self.proc = sp.Popen(PYTHON+['observer','LITE',self.stamp], start_new_session=True)
        wait(lambda: self.ready(), 12)

    def loaded(self):
        p = server(self.cg, self.r['id'])
        maps = (p/'maps').read_text()
        libs = {str(Path(name).resolve()):value for name,value in self.r['files'].items()
                if name.endswith('.so') and '/gz-gui-8/plugins/' not in name
                and name != str(H/'StopAtPause.so')}
        require(len(libs) == 7 and all(name in maps for name in libs), 'Sai binary Gazebo')
        for name,value in libs.items():
            verify(Path(name), value)
        write(Path('loaded.json'), dict(pid=int(p.name), libraries=libs))

    def ready(self):
        require(self.proc.poll() is None, 'Mất observer')
        return Path('ready.json').exists()

    def check(self):
        require(self.ready() and time.time()-Path('gui.pulse').stat().st_mtime < 2, 'Mất GUI')

    def finish(self):
        if self.proc is None:
            return
        try:
            self.rc = self.proc.wait(timeout=4)
        except sp.TimeoutExpired:
            os.killpg(self.proc.pid, 15)
            try:
                self.proc.wait(timeout=3)
            except sp.TimeoutExpired:
                os.killpg(self.proc.pid, 9)
                self.proc.wait()
        print('Observer rc', self.rc, flush=True)

    def confirm(self):
        require(self.rc == 0 and Path('view.json').exists(), 'Không đủ bằng chứng GUI')


def execute(role, r, stamp, cg):
    if role == 'observer':
        from .observer import watch
        watch(r, cg)
        return
    folder = Path.cwd()
    sys.path[:0] = [str(folder), '/opt/ros/jazzy/lib/python3.12/site-packages']
    path = folder/('guard.py' if role == 'monitor' else 'live.py')

    def reserve(x, why):
        try:
            resources()
            isolation(r['id'])
        except Exception:
            why.append('Dự phòng hoặc cô lập')

    ctx = dict(__file__=str(path), __name__='__main__', viewer=Viewer(cg, r, stamp),
               live_argv=PYTHON+['live','LITE',stamp], reserve=reserve)
    exec(compile(path.read_bytes(), str(path), 'exec'), ctx)
    if role == 'monitor':
        write(folder/'result.json', dict(state='closed', peak=int((cg/'memory.peak').read_text())))
