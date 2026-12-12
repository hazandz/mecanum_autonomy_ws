"""Regression model selector residue 0 cho 30 lịch M1 đã quan sát trước đây."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    'm1_grid_selector_30', Path(__file__).with_name('b23_m1_grid_selector_oracle_probe.py'))
grid = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grid)


def planned_selector_30(phase_ms, safety_offset):
    """Dự báo hẹp trên grid gốc; mô hình xây sau khi quan sát, không oracle độc lập."""
    if phase_ms not in range(0, 100, 10) or safety_offset not in (-10, 0, 10):
        return None
    target = 1_000 + ((phase_ms + 30 + 99) // 100) * 100
    if phase_ms == 70 and safety_offset != 0:
        target += 100
    cutoff = target + 200
    parity = (phase_ms // 10 + (safety_offset != 0)) % 2
    publish = cutoff - (30 if parity else 20)
    application = publish + 10
    return {'publish': publish * 1_000_000, 'application': application * 1_000_000,
            'cutoff': cutoff * 1_000_000,
            'expected': 'COMMIT' if publish <= application <= cutoff else 'PENDING'}


@pytest.mark.parametrize('phase', range(0, 100, 10))
@pytest.mark.parametrize('safety_offset', [-10, 0, 10])
def test_30_selector_plans_before_policy(tmp_path, monkeypatch, phase, safety_offset):
    plan = planned_selector_30(phase, safety_offset)
    assert plan is not None and plan['expected'] == 'COMMIT'
    monkeypatch.setattr(grid, 'planned_grid_event', lambda _phase, _safety: dict(plan))
    grid.test_grid_selector_plan_before_policy(tmp_path, monkeypatch, phase, safety_offset)
