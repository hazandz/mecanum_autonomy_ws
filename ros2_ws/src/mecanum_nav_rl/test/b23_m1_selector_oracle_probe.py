"""Pilot model lịch receipt/application/cutoff trước khi gọi policy_step."""
import importlib.util
import json
from pathlib import Path

import pytest
from rclpy.serialization import deserialize_message
from mecanum_nav_rl_interfaces.msg import SimulationContactState
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending, LocalTrainingB1Adapter
from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns

spec = importlib.util.spec_from_file_location(
    'm1_selector_oracle_matrix', Path(__file__).with_name('b23_m1_policy_matrix_probe.py'))
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def planned_selector_event(phase_ms):
    """Dự báo pilot Safety=0, delay=0; ngoài điều kiện là UNKNOWN.

    Clock ROS có cùng residue 5 ms, scan 100 ms và physics 10 ms;
    giả định nhịp selector/producer như scheduler fixture. Không mô hình DDS.
    """
    if phase_ms not in (65, 75, 85):
        return None
    cutoff = (1_205 if phase_ms < 80 else 1_305) * 1_000_000
    if (phase_ms // 10) % 2:
        publish = cutoff - 20_000_000
    else:
        publish = cutoff
    application = publish + 10_000_000
    return {'publish': publish, 'application': application, 'cutoff': cutoff,
            'expected': 'COMMIT' if publish <= application <= cutoff else 'PENDING'}


@pytest.mark.parametrize('phase', [65, 75, 85])
def test_selector_event_plan_before_policy(tmp_path, monkeypatch, phase):
    plan = planned_selector_event(phase)
    assert plan is not None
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
    scenario = f'mx_{phase}_0_0_-10'
    matrix.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    assert len(matrix.MATRIX_OUTCOMES) == before + 1
    _, outcome = matrix.MATRIX_OUTCOMES[-1]
    expected_proof = 'PROVEN' if plan['expected'] == 'COMMIT' else 'PENDING'
    matches = [row for row in rows if row[1:] == (
        plan['publish'], plan['application'], plan['cutoff'], expected_proof)]
    assert matches, (plan, rows)
    selected_key = matches[0][0]
    applied_rows = [json.loads(line)['facts'] for line in
                    (tmp_path / 'policy_backend_applied.jsonl').read_text().splitlines()]
    assert any(row['publish_sequence'] == selected_key and row['stamp_ns'] == plan['application']
               for row in applied_rows)
    trace = json.loads((tmp_path / 'native-gate-trace.json').read_text())
    assert any(row[0] == 'consume' and row[2] == 3 and row[3] == selected_key for row in trace)
    if plan['expected'] == 'COMMIT':
        assert outcome == 'COMMIT'
    else:
        assert outcome.startswith('TimeoutError:POLICY step missing facts before deadline:')
    print('M1_SELECTOR_PLAN', phase, plan, outcome)
