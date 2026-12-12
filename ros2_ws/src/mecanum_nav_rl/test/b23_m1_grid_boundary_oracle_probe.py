"""Holdout giả thuyết selector residue 70 tại ranh giới Safety."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    'm1_grid_selector_pilot', Path(__file__).with_name('b23_m1_grid_selector_oracle_probe.py'))
grid = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grid)


def planned_boundary(phase_ms, safety_offset):
    """Dự báo fixture residue 70; model chưa chứng minh ngoài horizon này."""
    if phase_ms not in (170, 270) or safety_offset not in (-10, 0, 10):
        return None
    target = 1_000 + ((phase_ms + 30 + 99) // 100) * 100
    if safety_offset != 0:
        target += 100
    cutoff = target + 200
    parity = (phase_ms // 10 + (safety_offset != 0)) % 2
    publish = cutoff - (30 if parity else 20)
    application = publish + 10
    return {'publish': publish * 1_000_000, 'application': application * 1_000_000,
            'cutoff': cutoff * 1_000_000,
            'expected': 'COMMIT' if publish <= application <= cutoff else 'PENDING'}


@pytest.mark.parametrize('phase', [170, 270])
@pytest.mark.parametrize('safety_offset', [-10, 0, 10])
def test_grid_boundary_plan_before_policy(tmp_path, monkeypatch, phase, safety_offset):
    plan = planned_boundary(phase, safety_offset)
    assert plan is not None and plan['expected'] == 'COMMIT'
    monkeypatch.setattr(grid, 'planned_grid_event', lambda _phase, _safety: dict(plan))
    grid.test_grid_selector_plan_before_policy(tmp_path, monkeypatch, phase, safety_offset)
