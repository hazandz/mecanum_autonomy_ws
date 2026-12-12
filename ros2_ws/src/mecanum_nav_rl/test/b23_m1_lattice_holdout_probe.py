"""Holdout điều kiện cần lattice trên phase chưa dùng để xây model."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    'm1_lattice_matrix_fixture', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


@pytest.mark.parametrize('phase,delay,final,possible', [
    (phase, delay, final, possible)
    for phase in (2, 12, 22)
    for delay, final, possible in ((0, -10, True), (0, 0, False), (1, -10, False))
])
def test_holdout_lattice_necessary_condition(tmp_path, monkeypatch, phase, delay, final, possible):
    assert os.environ.get('M1_BACKEND_SPLIT') == '1'
    assert os.environ.get('M1_NATIVE_GATE') == '1'
    assert matrix._lattice_witness_possible(phase, delay, final) is possible
    scenario = f'mx_{phase}_{delay}_0_{final}'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    rows = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
    selected = [row for row in rows
                if row['event'] == 'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF']
    if not possible:
        assert not selected
