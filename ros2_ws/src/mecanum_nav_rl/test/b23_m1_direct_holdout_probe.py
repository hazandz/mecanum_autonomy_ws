"""Kiểm giả thuyết callback direct trên phase holdout scheduler ảo."""
import importlib.util
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

spec = importlib.util.spec_from_file_location(
    'm1_direct_holdout_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


@pytest.mark.parametrize('phase', [5, 15, 25])
def test_zero_delay_holdout_direct_callback(tmp_path, monkeypatch, phase):
    # Kỳ vọng trước khi gọi: witness zero delay được đưa vào callback direct.
    # Không dự báo fence, ACK, application hay B1.
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    original = TrainingWorkerIO.align_policy_step_launch_window
    callbacks = []
    async def inspect(self, *args, **kwargs):
        callback = kwargs.get('after_native_ingress')
        if callback is not None:
            async def wrapped(aligned):
                callbacks.append((aligned.get('native_direct_output'), aligned.get('receipt')))
                return await callback(aligned)
            kwargs['after_native_ingress'] = wrapped
        return await original(self, *args, **kwargs)
    monkeypatch.setattr(TrainingWorkerIO, 'align_policy_step_launch_window', inspect)
    matrix.test_m1_real_policy_step_one_virtual_schedule(
        tmp_path, monkeypatch, f'mx_{phase}_0_0_-10')
    assert callbacks and callbacks[0] == (True, None)
