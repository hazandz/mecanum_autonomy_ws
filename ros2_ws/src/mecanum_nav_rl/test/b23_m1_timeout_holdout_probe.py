"""Dự báo lỗi đầu với giả định liveness có giới hạn của fixture M1."""
import importlib.util
import json
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

spec = importlib.util.spec_from_file_location(
    'm1_timeout_holdout_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def predict_first_error(phase, safety_offset, native_ticks, final_offset):
    """Model hẹp: Safety 20ms, ít nhất một delay dương, không fault.

    Giả định pause luôn tiến clock, receipt Safety đều, không overflow; native
    watchdog 100ms không hết và không có ngoại lệ khác. Ngoài phase pilot UNKNOWN.
    """
    if (phase not in (33, 43, 53) or safety_offset not in (-10, 0, 10)
            or native_ticks not in (0, 1, 2) or final_offset not in (-10, 0, 10)
            or (native_ticks == 0 and final_offset == -10)):
        return None
    return ('TimeoutError:post-cutoff native SAFE_STOP ingress with POLICY bind window: '
            'deadline expired')


@pytest.mark.parametrize('phase', [33, 43, 53])
@pytest.mark.parametrize('safety_offset', [-10, 0, 10])
@pytest.mark.parametrize(('native_ticks', 'final_offset'), [
    (0, 0), (0, 10), (1, -10), (1, 0), (1, 10), (2, -10), (2, 0), (2, 10),
])
def test_first_error_liveness_holdout(tmp_path, monkeypatch, phase, safety_offset,
                                      native_ticks, final_offset):
    expected = predict_first_error(phase, safety_offset, native_ticks, final_offset)
    assert expected is not None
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
    before = len(matrix.MATRIX_OUTCOMES)
    scenario = f'mx_{phase}_{native_ticks}_{safety_offset}_{final_offset}'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    assert len(matrix.MATRIX_OUTCOMES) == before + 1
    name, observed = matrix.MATRIX_OUTCOMES[-1]
    assert name == scenario and observed == expected
    assert not callbacks and not (tmp_path / 'b1_transition_committed.jsonl').exists()
    native = [row for row in (json.loads(line) for line in
              (tmp_path / 'native-events.jsonl').read_text().splitlines())
              if row.get('kind') == 'B23_SAFE_STOP_RECEIPT_INGRESS']
    times = [int(row['fields']['receive_ns']) for row in native]
    assert len(times) > 2 and all(0 <= b - a <= 100_000_000 for a, b in zip(times, times[1:]))
    trace = json.loads((tmp_path / 'native-gate-trace.json').read_text())
    assert not any(row[0] == 'bind' and row[3] for row in trace)
    assert any(row[0] == 'inhibit' and row[2:] == [1, 1, 0] for row in trace)
    print('M1_TIMEOUT_HOLDOUT', scenario, observed,
          'max_native_gap_ns', max(b - a for a, b in zip(times, times[1:])))
