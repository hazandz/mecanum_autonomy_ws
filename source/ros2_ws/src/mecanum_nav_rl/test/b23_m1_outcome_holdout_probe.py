"""Dự đoán trước kết quả ba phase holdout trên scheduler M1."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    'm1_outcome_holdout_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


@pytest.mark.parametrize(('phase', 'expected'), [
    (35, 'COMMIT'), (45, 'TIMEOUT'), (55, 'COMMIT'),
])
def test_phase_outcome_holdout(tmp_path, monkeypatch, phase, expected):
    # Kỳ vọng đăng ký trước khi gọi production, dựa giả thuyết parity tick
    # từ holdout 5/15/25; không phải kỳ vọng acceptance hay runtime.
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    before = len(matrix.MATRIX_OUTCOMES)
    matrix.test_m1_real_policy_step_one_virtual_schedule(
        tmp_path, monkeypatch, f'mx_{phase}_0_0_-10')
    assert len(matrix.MATRIX_OUTCOMES) == before + 1
    scenario, observed = matrix.MATRIX_OUTCOMES[-1]
    assert scenario == f'mx_{phase}_0_0_-10'
    print('M1_HOLDOUT_OUTCOME', scenario, observed)
    if expected == 'COMMIT':
        assert observed == 'COMMIT'
    else:
        assert observed == ('TimeoutError:POLICY step missing facts before deadline: '
                            'selected receipt lacks native application at/before cutoff')


@pytest.mark.parametrize('phase', [100, 110])
@pytest.mark.parametrize('safety_offset', [-10, 0, 10])
def test_periodic_grid_holdout(tmp_path, monkeypatch, phase, safety_offset):
    # Giả thuyết trước chạy: dịch phase tròn 100 ms giữ kết quả commit
    # với Final/native delay 0. Không khẳng định tính tuần hoàn runtime.
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    before = len(matrix.MATRIX_OUTCOMES)
    scenario = f'mx_{phase}_0_{safety_offset}_-10'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    assert len(matrix.MATRIX_OUTCOMES) == before + 1
    name, observed = matrix.MATRIX_OUTCOMES[-1]
    print('M1_GRID_HOLDOUT', name, observed)
    assert name == scenario and observed == 'COMMIT'
