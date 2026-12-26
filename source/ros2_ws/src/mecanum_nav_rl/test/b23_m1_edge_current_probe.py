"""Snapshot bounded native/current tại biên holdout geometry; fixture offline."""
import importlib.util
import json
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

spec = importlib.util.spec_from_file_location(
    'm1_edge_current_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


@pytest.mark.parametrize('phase', [5, 15, 25])
def test_native_current_edge_snapshot(tmp_path, monkeypatch, phase):
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    original = TrainingWorkerIO.read_native_input_watermark
    snapshots = []
    def inspect(self):
        result = original(self)
        if (not snapshots and 2_175_000_000 <= self.now() < 2_175_000_100
                and self.ros_now() == 1_175_000_000):
            current = self.safety.local_training.last_output.sequence
            entries = [(int(key[2]), int(key[3])) for key in self._native_safe_stop_ingress
                       if int(key[3]) >= 1_155_000_000]
            snapshots.append({'steady_ns': self.now(), 'ros_ns': self.ros_now(),
                              'current_source_sequence': current, 'native': sorted(entries)})
        return result
    monkeypatch.setattr(TrainingWorkerIO, 'read_native_input_watermark', inspect)
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, f'mx_{phase}_1_0_-10')
    (tmp_path / 'edge-current-snapshot.json').write_text(json.dumps(snapshots, indent=2))
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    sources = {source for source, _stamp in snapshot['native']}
    if phase == 15:
        assert snapshot['current_source_sequence'] == 11
        assert 10 in sources and 11 not in sources
    else:
        assert snapshot['current_source_sequence'] in sources
