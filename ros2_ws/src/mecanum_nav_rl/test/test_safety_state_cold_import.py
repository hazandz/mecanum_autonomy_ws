"""Hồi quy import lần đầu trong đường phát SafetyState của B2.3."""

import json
from pathlib import Path
import subprocess
import sys


def test_first_safety_tick_does_not_load_payload_converter():
    """Chặn import lạnh có chủ đích trong process mới, qua tick và ingress thật."""
    script = Path(__file__).with_name('test_safety_state_cold_import.py')
    result = subprocess.run(
        [sys.executable, '-B', str(script)], capture_output=True, text=True, timeout=15,
        check=True,
    )
    facts = json.loads(result.stdout)
    assert facts['states_published'] == 2
    assert facts['source_sequences'] == [1, 2]
    assert not facts['import_during_tick'], facts


def _measure_first_tick():
    import importlib.abc
    import runpy
    import threading
    import time

    converter = 'rosidl_runtime_py.convert'
    assert converter not in sys.modules, 'hồi quy cần process chưa nạp converter'
    active = threading.Event()
    import_during_tick = threading.Event()

    class HoldColdConverter(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname == converter and active.is_set():
                import_during_tick.set()
                # Mô phỏng import lạnh chậm. Đồng hồ admission của fixture
                # chạy độc lập với thời gian thực của phép thử.
                threading.Event().wait(0.12)
            return None

    sys.meta_path.insert(0, HoldColdConverter())
    directory = Path(__file__).parent
    safety_fixture = runpy.run_path(str(directory / 'test_local_training_safety.py'))
    ingress_fixture = runpy.run_path(str(directory / 'test_local_training_ingress.py'))
    safety = safety_fixture['local_adapter'].__wrapped__()
    source = ingress_fixture['source'].__wrapped__()
    source.ingress.bind_safety_publisher_gid(b'x' * 16)
    safety.adapter.set_policy_hold(True)
    states = []
    safety.adapter.publish_state = lambda state: source.ingress.publish_safety_state(
        state, publish=states.append, source_instance_id=44)

    tick_ns = []
    active.set()
    for _ in range(2):
        started = time.monotonic_ns()
        safety.adapter.tick()
        tick_ns.append(time.monotonic_ns() - started)
        safety.advance()
    active.clear()
    assert all(m.source == m.SOURCE_SAFE_STOP for m in safety.published)
    assert all(m.twist.linear.x == m.twist.linear.y == m.twist.angular.z == 0
               for m in safety.published)
    facts = {
        'import_during_tick': import_during_tick.is_set(),
        'states_published': len(states),
        'source_sequences': [m.sequence for m in safety.published],
        'tick_ns': tick_ns,
    }
    print(json.dumps(facts))


if __name__ == '__main__':
    _measure_first_tick()
