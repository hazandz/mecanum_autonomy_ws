"""Giả thuyết selector có target sau preparation; chỉ scheduler M1 ảo."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    'm1_selector_pilot', Path(__file__).with_name('b23_m1_selector_oracle_probe.py'))
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def planned_selector_v2(phase_ms):
    """Dự báo hẹp Safety=0, delay=0, phase residue 5; ngoài scope UNKNOWN."""
    if type(phase_ms) is not int or phase_ms < 0 or phase_ms % 10 != 5:
        return None
    # Giả thuyết: preparation đưa ROS ít nhất 30ms, biên scan trần.
    target_ms = 1_000 + ((phase_ms + 30 + 99) // 100) * 100
    cutoff_ms = target_ms + 105
    publish_ms = cutoff_ms - 20 if (phase_ms // 10) % 2 else cutoff_ms
    application_ms = publish_ms + 10
    return {'publish': publish_ms * 1_000_000, 'application': application_ms * 1_000_000,
            'cutoff': cutoff_ms * 1_000_000,
            'expected': 'COMMIT' if publish_ms <= application_ms <= cutoff_ms else 'PENDING'}


@pytest.mark.parametrize(('phase', 'expected'), [(95, 'COMMIT'), (105, 'PENDING'), (115, 'COMMIT')])
def test_selector_model_v2_new_holdout(tmp_path, monkeypatch, phase, expected):
    # Plan và outcome được chốt trước policy_step, không sửa theo kết quả.
    plan = planned_selector_v2(phase)
    assert plan is not None and plan['expected'] == expected
    monkeypatch.setattr(pilot, 'planned_selector_event', lambda _phase: dict(plan))
    pilot.test_selector_event_plan_before_policy(tmp_path, monkeypatch, phase)
