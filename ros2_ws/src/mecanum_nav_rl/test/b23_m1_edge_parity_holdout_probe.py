"""Holdout dự báo current-output race tại biên hình học fixture M1."""
import importlib.util
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

spec = importlib.util.spec_from_file_location(
    'm1_edge_parity_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def predict_callback(phase):
    """Giả thuyết Safety 0, native 1 tick, Final delay 0; phase residue 5."""
    if phase not in (35, 45, 55):
        return None
    return (phase // 10) % 2 == 0


@pytest.mark.parametrize(('phase', 'expected'), [(35, False), (45, True), (55, False)])
def test_edge_parity_holdout(tmp_path, monkeypatch, phase, expected):
    assert predict_callback(phase) is expected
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
    scenario = f'mx_{phase}_1_0_-10'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    assert bool(callbacks) is expected
