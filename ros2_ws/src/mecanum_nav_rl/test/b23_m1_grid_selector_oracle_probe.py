"""Dự báo hẹp receipt/application/cutoff cho residue 0 trên holdout M1."""
import importlib.util
import json
from pathlib import Path

import pytest
from rclpy.serialization import deserialize_message
from mecanum_nav_rl_interfaces.msg import SimulationContactState
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending, LocalTrainingB1Adapter
from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns

spec = importlib.util.spec_from_file_location(
    'm1_grid_selector_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def planned_grid_event(phase_ms, safety_offset):
    """Horizon pilot 120/130, native và Final delay 0; ngoài scope UNKNOWN."""
    if phase_ms not in (120, 130) or safety_offset not in (-10, 0, 10):
        return None
    target = 1_000 + ((phase_ms + 30 + 99) // 100) * 100
    cutoff = target + 200
    parity = (phase_ms // 10 + (safety_offset != 0)) % 2
    publish = cutoff - (30 if parity else 20)
    application = publish + 10
    return {'publish': publish * 1_000_000, 'application': application * 1_000_000,
            'cutoff': cutoff * 1_000_000,
            'expected': 'COMMIT' if publish <= application <= cutoff else 'PENDING'}


@pytest.mark.parametrize('phase', [120, 130])
@pytest.mark.parametrize('safety_offset', [-10, 0, 10])
def test_grid_selector_plan_before_policy(tmp_path, monkeypatch, phase, safety_offset):
    plan = planned_grid_event(phase, safety_offset)
    assert plan is not None and plan['expected'] == 'COMMIT'
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.delenv('M1_GEOMETRY_ORACLE', raising=False)
    rows = []
    original = LocalTrainingB1Adapter._prove_application
    def inspect(self, receipt, cutoff_ns):
        raw = self.ingress._application_bytes.get(receipt.final_publish_sequence)
        application = None if raw is None else stamp_ns(
            deserialize_message(raw, SimulationContactState).applied_sim_stamp)
        try:
            result = original(self, receipt, cutoff_ns)
        except B1SnapshotPending:
            outcome = 'PENDING'
            raise
        else:
            outcome = 'PROVEN'
            return result
        finally:
            if str(receipt.source) == 'ReceiptSource.POLICY' and len(rows) < 32:
                item = (receipt.final_publish_sequence, receipt.publish_stamp_ns,
                        application, cutoff_ns, outcome)
                if item not in rows:
                    rows.append(item)
    monkeypatch.setattr(LocalTrainingB1Adapter, '_prove_application', inspect)
    before = len(matrix.MATRIX_OUTCOMES)
    scenario = f'mx_{phase}_0_{safety_offset}_-10'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    assert len(matrix.MATRIX_OUTCOMES) == before + 1
    _, outcome = matrix.MATRIX_OUTCOMES[-1]
    matches = [row for row in rows if row[1:] == (
        plan['publish'], plan['application'], plan['cutoff'], 'PROVEN')]
    assert matches, (plan, rows)
    selected_key = matches[0][0]
    applied = [json.loads(line)['facts'] for line in
               (tmp_path / 'policy_backend_applied.jsonl').read_text().splitlines()]
    assert any(row['publish_sequence'] == selected_key and row['stamp_ns'] == plan['application']
               for row in applied)
    trace = json.loads((tmp_path / 'native-gate-trace.json').read_text())
    assert any(row[0] == 'consume' and row[2] == 3 and row[3] == selected_key for row in trace)
    assert outcome == 'COMMIT'
    print('M1_GRID_SELECTOR_PLAN', scenario, plan, outcome)
