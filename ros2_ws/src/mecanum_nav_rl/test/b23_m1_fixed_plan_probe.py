"""Bảng dự báo cố định 270 lịch M1, model xây sau khi quan sát lịch cũ."""
import hashlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import sys

import pytest


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


geometry = load('m1_fixed_geometry', 'b23_m1_geometry_oracle.py')
selector = load('m1_fixed_selector', 'b23_m1_30_selector_oracle_probe.py')
grid = selector.grid


def make_plan():
    """Lập plan có điều kiện trước phiên; không suy lỗi ngoài giả định fixture."""
    entries = []
    for phase, delay, safety, final in itertools.product(
            range(0, 100, 10), range(3), (-10, 0, 10), (-10, 0, 10)):
        no_bind = geometry.classify_outcome(phase, delay, safety, final) == 'NO_BIND_NO_B1'
        selection = None if no_bind else selector.planned_selector_30(phase, safety)
        if not no_bind and (delay != 0 or final != -10 or selection is None):
            raise AssertionError('Model không bao phủ axes cần selector')
        entries.append({
            'scenario': f'mx_{phase}_{delay}_{safety}_{final}',
            'axes': {'phase_ms': phase, 'native_ticks': delay,
                     'safety_offset_ms': safety, 'final_offset_ms': final},
            'assumptions': ['R01a early bind', 'fixture split scheduler',
                            'physics 10ms', 'scan 100ms', 'fake ACK one tick',
                            'Final delay 10+offset ms', 'no injected fault',
                            'clock progresses', 'healthy periodic Safety 20ms',
                            'no queue overflow or other fault', 'native watchdog 100ms'],
            'cause': 'NO_GEOMETRY' if no_bind else 'PREDICTED_APPLIED_BY_CUTOFF',
            'expected': 'NO_BIND_NO_B1' if no_bind else 'COMMIT',
            'first_error': ('TimeoutError:post-cutoff native SAFE_STOP ingress with POLICY bind window: '
                            'deadline expired') if no_bind else 'NONE',
            'cleanup': 'FIXTURE_INVALIDATE_FAULTED_EMPTY_NO_PENDING',
            'ledger': 'NO_B1' if no_bind else 'FOUR_LEDGER_FIXTURE_JOIN',
            'selector': selection,
        })
    return {'schema': 'm1-fixed-plan/v2',
            'provenance': 'model after observing original grid; not independent liveness oracle',
            'cases': entries}


def plan_bytes():
    return (json.dumps(make_plan(), sort_keys=True, indent=2) + '\n').encode()


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--emit-plan':
        raise SystemExit('Dùng --emit-plan <đường dẫn trong _b23/m1>')
    target = Path(sys.argv[2]).resolve()
    permitted = (Path.cwd() / '_b23/m1').resolve()
    if not target.is_relative_to(permitted):
        raise SystemExit('Plan chỉ được ghi trong _b23/m1')
    data = plan_bytes()
    with target.open('xb') as stream:
        stream.write(data)
    print(hashlib.sha256(data).hexdigest(), len(data))


@pytest.fixture(scope='session')
def frozen_plan():
    path = Path(os.environ['M1_PLAN_FILE'])
    data = path.read_bytes()
    assert data == plan_bytes(), 'Plan đã đổi hoặc không được tạo trước'
    plan = json.loads(data)
    assert len(plan['cases']) == 270
    assert sum(row['expected'] == 'NO_BIND_NO_B1' for row in plan['cases']) == 240
    assert sum(row['expected'] == 'COMMIT' for row in plan['cases']) == 30
    return {row['scenario']: row for row in plan['cases']}


@pytest.mark.parametrize('scenario', [f'mx_{p}_{d}_{s}_{f}' for p, d, s, f in
    itertools.product(range(0, 100, 10), range(3), (-10, 0, 10), (-10, 0, 10))])
def test_fixed_plan_policy_gate(tmp_path, monkeypatch, frozen_plan, scenario):
    plan = frozen_plan[scenario]
    axes = plan['axes']
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    if plan['expected'] == 'NO_BIND_NO_B1':
        monkeypatch.setenv('M1_GEOMETRY_ORACLE', '1')
        monkeypatch.setenv('M1_GEOMETRY_OUTCOME', '1')
        before = len(grid.matrix.MATRIX_OUTCOMES)
        grid.matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
        assert len(grid.matrix.MATRIX_OUTCOMES) == before + 1
        assert grid.matrix.MATRIX_OUTCOMES[-1] == (scenario, plan['first_error'])
        assert not (tmp_path / 'b1_transition_committed.jsonl').exists()
        native = [row for row in (json.loads(line) for line in
                  (tmp_path / 'native-events.jsonl').read_text().splitlines())
                  if row.get('kind') == 'B23_SAFE_STOP_RECEIPT_INGRESS']
        times = [int(row['fields']['receive_ns']) for row in native]
        assert len(times) > 2 and all(0 <= b - a <= 100_000_000
                                      for a, b in zip(times, times[1:]))
    else:
        selector_plan = plan['selector']
        monkeypatch.setattr(grid, 'planned_grid_event', lambda _phase, _safety: dict(selector_plan))
        grid.test_grid_selector_plan_before_policy(
            tmp_path, monkeypatch, axes['phase_ms'], axes['safety_offset_ms'])
    trace = json.loads((tmp_path / 'native-gate-trace.json').read_text())
    assert any(row[0] == 'inhibit' and row[2:] == [1, 1, 0] for row in trace)
