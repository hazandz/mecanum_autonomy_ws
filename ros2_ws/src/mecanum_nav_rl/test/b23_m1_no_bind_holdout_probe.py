"""Holdout độc lập của dự báo không BIND theo hình học fixture."""
import importlib.util
import json
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

spec = importlib.util.spec_from_file_location(
    'm1_no_bind_holdout_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def expected_no_bind(phase_ms, safety_offset, native_ticks, final_offset):
    """Model dự báo trước cho delay dương; ngoài scope UNKNOWN."""
    if (phase_ms not in (3, 13, 23) or safety_offset not in (-10, 0, 10)
            or native_ticks not in (0, 1, 2) or final_offset not in (-10, 0, 10)
            or (native_ticks == 0 and final_offset == -10)):
        return None
    # Một chuyển giao trễ buộc physics tiến ít nhất 10 ms trước poll.
    # Cả stamp receipt và current ROS phải nằm trong [65,75] ms sau scan.
    for tick in range(10):
        receipt = (phase_ms + tick * 10) % 100
        if 65 <= receipt <= 75 and 65 <= receipt + 10 <= 75:
            return None
    return 'NO_BIND_NO_B1'


@pytest.mark.parametrize('phase', [3, 13, 23])
@pytest.mark.parametrize('safety_offset', [-10, 0, 10])
@pytest.mark.parametrize(('native_ticks', 'final_offset'), [
    (0, 0), (0, 10), (1, -10), (1, 0), (1, 10), (2, -10), (2, 0), (2, 10),
])
def test_no_bind_on_unseen_phase(tmp_path, monkeypatch, phase, safety_offset,
                                 native_ticks, final_offset):
    prediction = expected_no_bind(phase, safety_offset, native_ticks, final_offset)
    assert prediction == 'NO_BIND_NO_B1'
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    original = TrainingWorkerIO.align_policy_step_launch_window
    callbacks = []
    async def inspect(self, *args, **kwargs):
        callback = kwargs.get('after_native_ingress')
        if callback is not None:
            async def wrapped(aligned):
                callbacks.append(True)
                return await callback(aligned)
            kwargs['after_native_ingress'] = wrapped
        return await original(self, *args, **kwargs)
    monkeypatch.setattr(TrainingWorkerIO, 'align_policy_step_launch_window', inspect)
    scenario = f'mx_{phase}_{native_ticks}_{safety_offset}_{final_offset}'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    events = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
    assert not callbacks
    assert not any(row['event'] == 'CONTROL_REQUEST'
                   and row['facts'].get('operation') == Control.Request.OP_BIND_PENDING_STEP
                   for row in events)
    assert not (tmp_path / 'b1_transition_committed.jsonl').exists()
    trace = json.loads((tmp_path / 'native-gate-trace.json').read_text())
    assert not any(row[0] == 'bind' and row[3] for row in trace)
    assert any(row[0] == 'inhibit' and row[2:] == [1, 1, 0] for row in trace)
