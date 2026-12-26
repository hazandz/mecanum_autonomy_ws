"""Một policy fixture với ACK giả 1 và 2 physics tick, gate C++ thật."""
import importlib.util
import json
import os
from pathlib import Path

from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

spec = importlib.util.spec_from_file_location(
    'm1_ack_matrix_fixture', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def test_ack_delay_with_independent_physics(tmp_path, monkeypatch):
    assert os.environ.get('M1_BACKEND_SPLIT') == '1'
    assert os.environ.get('M1_NATIVE_GATE') == '1'
    summaries = []
    for ticks in (1, 2):
        monkeypatch.setenv('M1_ACK_DELAY_TICKS', str(ticks))
        root = tmp_path / str(ticks)
        root.mkdir()
        matrix.test_m1_real_policy_step_one_virtual_schedule(
            root, monkeypatch, 'mx_0_0_-10_-10')
        rows = [json.loads(line) for line in (root / 'worker-events.jsonl').read_text().splitlines()]
        request = next(row for row in rows if row['event'] == 'CONTROL_REQUEST'
                       and row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP)
        ack = next(row for row in rows if row['event'] == 'ACK_OBSERVED')
        start, end = request['facts']['started_ns'], ack['facts']['observed_ns']
        assert end - start == ticks * 10_000_000
        physics = [row for row in rows if row['event'] == 'PHYSICS_PAIR'
                   and start < row['collected_ns'] < end]
        if ticks == 2:
            assert physics
        issue = json.loads((root / 'policy_adapter_issued.jsonl').read_text())
        commit = json.loads((root / 'b1_transition_committed.jsonl').read_text())
        summaries.append((issue['facts']['transition_id'], commit['facts']['receipt_key']))
    assert summaries[0] == summaries[1]
