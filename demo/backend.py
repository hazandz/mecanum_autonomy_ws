"""Bộ nối BASIC và LITE. Không có thẩm quyền khởi động hoặc tiêu guard."""
import ast
import json
import math
import re
import sys
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET

from .data import Frame, LITE, PPO, ROOT, catalog, relevant, require, verify

CONFIG = ROOT / 'demo/observer.config'
WORLD = '/world/wp06_scan_probe_world'


def locked(target, scene):
    raise PermissionError('RUNTIME_NOT_APPROVED · cần duyệt Bridge, runner và guard một lượt')


def validate_layout(scene, start, goal, frame='world'):
    """Kiểm tĩnh preset, từ chối thay tọa độ khi chưa có contract riêng."""
    require(frame == 'world' and len(start) == 3 and len(goal) == 2
            and all(map(math.isfinite, (*start, *goal))), 'Frame hoặc tọa độ')
    require((tuple(start), tuple(goal)) == (scene.start, scene.goal),
            'Chỉ dùng preset gốc, chưa duyệt tọa độ tùy chỉnh')
    require(scene == catalog()[scene.key], 'Sai nguồn cảnh')


def _definitions(path, names, scope):
    tree = ast.parse(path.read_bytes())
    nodes = [n for n in tree.body if getattr(n, 'name', None) in names]
    require(len(nodes) == len(names), 'Thiếu định nghĩa BASIC')
    exec(compile(ast.Module(nodes, []), str(path), 'exec'), scope)


def basic(scene):
    session = locked('BASIC', scene)
    # Chỉ ghép trong tiến trình riêng của đúng một cảnh vì Env gắn F.rays và F.sweep.
    validate_layout(scene, scene.start, scene.goal)
    sys.path[:0] = [str(PPO), str(LITE)]
    import adapter
    import fixture_env
    import physics
    import sensor
    import limiter

    scope = dict(math=math, ph=physics, F=fixture_env, sensor=sensor,
                 local=physics.local, advance=physics.advance, extrema=physics.extrema)
    _definitions(PPO/'training/candidate/world.py.src', {'approach'}, scope)
    scope.update(world=SimpleNamespace(approach=scope['approach']),
                 guard=session.check_resources)
    _definitions(PPO/'training/core.py.src', {'moving', 'scan', 'travel', 'Env'}, scope)
    ref = json.loads((PPO/'blind.json').read_bytes())[int(scene.key[2:])]
    engine = scope['Env']([ref])
    policy = adapter.load('tailFK')
    observation, _ = engine.reset()

    def snapshot(state, reward=None):
        engine._check()
        scan, fk, receipt = engine.packets
        s = engine.state
        rays = tuple(v if math.isfinite(v) and .1 <= v <= 8 else None for v in scan.data)
        return Frame(s.epoch, scan.ns, tuple(s.p), s.distance, tuple(fk.data[1]),
                     limiter.velocity(s.limiter), receipt.ns, rays, state, reward)

    def advance():
        nonlocal observation
        session.check_resources('step')
        _, action, _ = adapter.target(policy, observation)
        observation, reward, done, truncated, info = engine.step(action)
        return snapshot(info['reason'] or 'Tiếp cận', reward), done or truncated

    return snapshot('Khởi tạo'), advance


def check_view(path=CONFIG):
    # Định dạng cấu hình gz-gui chứa nhiều phần tử cấp cao nhất.
    verify(path, '5885cc077a28de6c1ecb0a31b6dab22a97bb95a6e655c93d91ff29ac917632da')
    xml = ET.fromstring('<gui>'+path.read_text()+'</gui>')
    require([x.get('filename') for x in xml.iter('plugin')] ==
            ['MinimalScene', 'TransportSceneManager', 'InteractiveViewControl'],
            'Plugin ngoài danh sách chỉ xem')
    manager = xml.findall('plugin')[1]
    for tag, suffix in [('service', '/scene/info'), ('pose_topic', '/pose/info'),
                        ('deletion_topic', '/scene/deletion'), ('scene_topic', '/scene/info')]:
        require(manager.findtext(tag) == WORLD+suffix, 'Sai endpoint')
    require(xml.find('window/menus/drawer').get('default') == 'false'
            and xml.find('window/menus/plugins').get('show') == 'false', 'Menu mở')


def check_isolation(scene, session):
    require(session.world == scene.world and session.epoch == scene.epoch
            and session.seed == scene.seed and session.servers == (session.runner_server,)
            and session.runner_server > 0, 'Sai server hoặc cảnh')
    part = session.partition
    require(re.fullmatch(r'pf03-[0-9a-f]{32}', part) and part == session.server_partition
            and session.ip == '127.0.0.1' and session.private_network
            and session.ros_domain in range(1, 102) and session.domain_exclusive
            and session.namespace == '/sim/'+part.replace('-', '_')
            and session.external_publishers == 0 and session.ros_cmd_endpoints == 0
            and session.input_confined, 'Chưa cô lập SIM')


def check_binding(scene, folder):
    # Chỉ so tệp đã được runner chuẩn bị trong phiên riêng.
    case = json.loads((LITE/'cases.json').read_bytes())[int(scene.key[2:])]
    for key in ('case', 'seed', 'bias'):
        require(json.loads((folder/(key+'.json')).read_bytes()) == case[key],
                'Sai cấu hình '+key)
    require((folder/'boxes.sdf').read_bytes() == (LITE/'worlds'/scene.world).read_bytes()
            and not (folder/'batch').exists(), 'Sai world hoặc có batch')
    for src in (LITE/'session').iterdir():
        if src.is_file():
            require(src.read_bytes() == (folder/src.name).read_bytes(), 'Sai '+src.name)


def available(file):
    # Không chờ dòng viết dở, nhường vòng sự kiện sau mỗi lô nhỏ.
    for _ in range(1024):
        pos = file.tell()
        line = file.readline()
        if not line.endswith(b'\n'):
            file.seek(pos)
            return
        if relevant(line[:32].decode('ascii', errors='ignore')):
            yield json.loads(line)


def attach(scene):
    session = locked('LITE-3D-EVAL', scene)
    # Runner cung cấp phiên đã cô lập. Không khởi tạo server hay kế thừa env tùy ý.
    validate_layout(scene, scene.start, scene.goal)
    check_view()
    check_isolation(scene, session)
    check_binding(scene, session.folder)
    require(session.gui_home.is_dir() and not any(session.gui_home.iterdir())
            and session.view_display and session.plugin_set_verified
            and session.server_partition == session.partition, 'Môi trường GUI chưa cô lập')
    import subprocess
    from .ui import observe
    env = dict(HOME=str(session.gui_home), PATH='/usr/bin:/bin',
               DISPLAY=session.view_display, GZ_IP=session.ip, GZ_PARTITION=session.partition,
               GZ_SIM_RESOURCE_PATH=str(ROOT/'ros2_ws/src'),
               ROS_DOMAIN_ID=str(session.ros_domain), ROS_NAMESPACE=session.namespace,
               ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST')
    vendor = Path('/opt/ros/jazzy/opt')
    env['GZ_CONFIG_PATH'] = str(vendor/'gz_gui_vendor/share/gz')
    env['GZ_GUI_PLUGIN_PATH'] = str(vendor/'gz_gui_vendor/lib/gz-gui-8/plugins')
    env['LD_LIBRARY_PATH'] = ':'.join(str(p) for p in sorted(vendor.glob('*/lib')))
    gz = vendor/'gz_tools_vendor/bin/gz'
    with subprocess.Popen([str(gz), 'gui', '-c', str(CONFIG)], env=env,
                          cwd=session.gui_home, stdin=subprocess.DEVNULL) as gui:
        try:
            with (session.folder/'samples.jsonl').open('rb') as file:
                return observe(scene, session, gui, file)
        finally:
            if gui.poll() is None:
                gui.terminate()
                try:
                    gui.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    gui.kill()
                    gui.wait()
                    raise
