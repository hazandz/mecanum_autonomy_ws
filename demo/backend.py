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


def fixture_type(guard):
    sys.path[:0] = [str(PPO), str(LITE)]
    import fixture_env
    import physics
    import sensor
    import limiter

    scope = dict(math=math, ph=physics, F=fixture_env, sensor=sensor,
                 local=physics.local, advance=physics.advance, extrema=physics.extrema)
    _definitions(PPO/'training/candidate/world.py.src', {'approach'}, scope)
    scope.update(world=SimpleNamespace(approach=scope['approach']),
                 guard=guard)
    _definitions(PPO/'training/core.py.src', {'moving', 'scan', 'travel', 'Env'}, scope)
    return scope['Env']


def step_end(engine, info, done, truncated, start):
    """Mốc logic thuộc gói quan sát. Mốc tiếp xúc thuộc sweep vật lý."""
    s = engine.state
    require(info['dt_step'] == .1 and info['tick'] == s.tick == engine.endtick == start+10
            and len(engine.last_ticks) == 10 and bool(s.contact) == (info['reason']=='collision'),
            'Sai bước BASIC')
    if not s.contact:
        require(engine.k == s.tick, 'Thiếu tick vật lý')
        return None
    # Sau va chạm, Fixture không ghi thêm hàng vật lý cho phần đệm logic.
    # Đối chiếu riêng bản ghi cuối, không yêu cầu đuôi hold của bước tiếp theo.
    when, pair, pose = s.contact
    i = engine.k-start-1
    require(done and not truncated and s.done and 0 <= i < 10 and pair and
            [j for j,e in enumerate(engine.events) if e[3]] == [i], 'Va chạm thiếu chứng cứ')
    tick, _, _, dt, _, _, p = engine.last_ticks[i]
    require(tick == engine.k-1 and 0 <= dt <= .01 and when == tick/100+dt
            and p == pose == s.p and all(row[3]==0 and row[6]==pose
                                        for row in engine.last_ticks[i+1:]), 'Sai tiếp xúc BASIC')
    return dict(ns=round(when*1e9), seconds=when, pair=pair, pose=pose, tick=tick, dt=dt)


def basic(scene, session):
    from .episode import Episode
    if type(session) is Episode:
        session.confirm('2d', scene)
    else:
        from .session import validate
        validate(sys.orig_argv[-1], 'BASIC', 'basic')
        require(not scene.box, 'BASIC lịch sử chỉ hỗ trợ fk00')
    session.check_resources('reset')
    # Chỉ ghép trong tiến trình riêng của đúng một cảnh vì Env gắn F.rays và F.sweep.
    validate_layout(scene, scene.start, scene.goal)
    factory = fixture_type(session.check_resources)
    import adapter
    import limiter
    ref = json.loads((PPO/'blind.json').read_bytes())[int(scene.key[2:])]
    require(ref['seed'] == scene.seed and ref['kind'] == scene.kind and not ref['motion']
            and tuple(ref['start']) == scene.start and tuple(ref['goal']) == scene.goal
            and tuple(ref['bias']) == scene.bias and ref['blocks'] == ([list(scene.box)] if scene.box else []), 'Sai BASIC')
    engine = factory([ref])
    policy = adapter.load('tailFK')
    session.engine = engine
    observation, _ = engine.reset()

    def snapshot(state, reward=None):
        engine._check()
        scan, fk, receipt = engine.packets
        s = engine.state
        rays = tuple(v if math.isfinite(v) and .1 <= v <= 8 else None for v in scan.data)
        return Frame(s.epoch, scan.ns, tuple(s.p), s.distance, tuple(fk.data[1]),
                     limiter.velocity(s.limiter), receipt.ns, rays, state, reward,
                     xyz_q=(*s.p[:2], 0., 0., 0., math.sin(s.p[2]/2), math.cos(s.p[2]/2)),
                     observation=tuple(map(float, observation)), hit=bool(s.contact))

    def advance():
        nonlocal observation
        session.check_resources('step')
        before = observation
        mean, action, target = adapter.target(policy, observation)
        start = engine.k
        observation, reward, done, truncated, info = engine.step(action)
        contact = step_end(engine, info, done, truncated, start)
        session.record('step', ns=contact['ns'] if contact else info['tick']*10**7,
                       logical_tick=info['tick'], physics_ticks=engine.k, contact=contact, obs=before.tolist(), mean=mean.tolist(),
                       action=action.tolist(), target=target, ticks=engine.last_ticks,
                       margin=engine.margin, length=engine.length, reason=info['reason'],
                       reward=reward, T5=info['T5'])
        if contact:
            x,y,a = contact['pose']
            return Frame(engine.state.epoch,contact['ns'],(x,y,a),engine.state.distance,
                         None,None,None,(None,)*360,'Va chạm',reward,
                         xyz_q=(x,y,0.,0.,0.,math.sin(a/2),math.cos(a/2)),hit=True), True
        return snapshot(info['reason'] or 'Tiếp cận', reward), done or truncated

    return snapshot('Khởi tạo'), advance


def check_view(path=CONFIG):
    # Định dạng cấu hình gz-gui chứa nhiều phần tử cấp cao nhất.
    verify(path, '75af9385f631a55a754efd92257774b13f375a767634cacc23e1d4d00681a43e')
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
