"""Đối chứng production R08 motion verifier trên ledger/Physics tổng hợp."""
import importlib.util
import json
from pathlib import Path

import pytest

from mecanum_nav_rl.runtime_simulation.b23_runner import _r08_motion_coverage

spec = importlib.util.spec_from_file_location(
    'm1_r08_runner_fixture', Path(__file__).with_name('test_b23_runner.py'))
runner_fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner_fixture)


@pytest.mark.parametrize('fault', ['none', 'issue_uuid', 'receipt_key', 'application_uuid',
                                     'swapped_metadata', 'swapped_application', 'missing_application'])
def test_r08_motion_verifier_ledger_faults(tmp_path, fault):
    runner_fixture._write_r08_motion_fixture(tmp_path)
    if fault == 'issue_uuid':
        path = tmp_path / 'policy_adapter_issued.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        target = next(row for row in rows if row['facts']['transition_id'] == 't-0-6')
        target['facts']['transition_id'] = 't-wrong-0-6'
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    elif fault == 'receipt_key':
        path = tmp_path / 'policy_final_published.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows[0]['facts']['publish_sequence'] += 1
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    elif fault in ('application_uuid', 'swapped_metadata', 'swapped_application', 'missing_application'):
        path = tmp_path / 'policy_backend_applied.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        if fault == 'application_uuid':
            rows[0]['facts']['transition_id'] = 't-wrong-0-6'
        elif fault == 'swapped_metadata':
            rows[0]['facts']['publish_sequence'], rows[1]['facts']['publish_sequence'] = (
                rows[1]['facts']['publish_sequence'], rows[0]['facts']['publish_sequence'])
        elif fault == 'swapped_application':
            from rclpy.serialization import deserialize_message, serialize_message
            from mecanum_nav_rl_interfaces.msg import SimulationContactState
            statuses = [deserialize_message(bytes.fromhex(row['facts']['status_cdr_hex']),
                                            SimulationContactState) for row in rows[:2]]
            statuses[0].applied_final_publish_sequence, statuses[1].applied_final_publish_sequence = (
                statuses[1].applied_final_publish_sequence, statuses[0].applied_final_publish_sequence)
            for row, status in zip(rows[:2], statuses):
                row['facts']['status_cdr_hex'] = serialize_message(status).hex()
        else:
            rows = rows[1:]
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def verify():
        return _r08_motion_coverage(tmp_path, run_id='R08-TEST', invocation_id='inv-test',
                                    session_id='session', config_hash='config', backend_instance_id=3000)

    if fault in ('none', 'swapped_metadata'):
        result = verify()
        assert set(result['motion_windows']) == {'forward', 'reverse', 'lateral',
                                                   'rotation', 'diagonal', 'mixed'}
    else:
        with pytest.raises(RuntimeError, match='R08 motion coverage missing'):
            verify()
