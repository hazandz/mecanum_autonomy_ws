"""Kiểm giả thuyết sufficiency ở biên geometry fixture, không dự báo B1."""
import importlib.util
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

spec = importlib.util.spec_from_file_location(
    'm1_geometry_edge_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


@pytest.mark.parametrize('phase', [5, 15, 25])
def test_geometric_edge_reaches_callback(tmp_path, monkeypatch, phase):
    # Giả thuyết chốt trước: stamp 65ms và current 75ms đủ tới callback.
    # Safety 0, native 1 physics tick, Final delay 0; không dự báo B1.
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    original = TrainingWorkerIO.align_policy_step_launch_window
    callbacks = []
    async def inspect(self, *args, **kwargs):
        callback = kwargs.get('after_native_ingress')
        if callback is not None:
            async def wrapped(aligned):
                callbacks.append((aligned.get('publish_stamp_ns'), self.ros_now()))
                return await callback(aligned)
            kwargs['after_native_ingress'] = wrapped
        return await original(self, *args, **kwargs)
    monkeypatch.setattr(TrainingWorkerIO, 'align_policy_step_launch_window', inspect)
    scenario = f'mx_{phase}_1_0_-10'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    assert callbacks, ('geometry possible nhưng callback không tới', scenario)
