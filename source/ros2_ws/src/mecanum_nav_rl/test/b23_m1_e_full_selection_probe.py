"""Đối chứng E qua full stream/ledger sau một tick delay fixture."""
import importlib.util
import json
from pathlib import Path

import pytest
from rclpy.serialization import deserialize_message
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
from mecanum_nav_rl.core.issued_command_cutoff import CutoffStatus


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


chain = load('m1_e_selection_chain', 'test_b23_m1_policy_chain.py')
ledger = load('m1_e_selection_ledger', 'b23_m1_four_ledger_checker_probe.py')
stream = load('m1_e_selection_stream', 'b23_m1_full_stream_selection_probe.py')


def verify_selection(root, run_id):
    books = [stream.read(root / (name + '.jsonl')) for name in (
        'policy_adapter_issued', 'policy_final_published',
        'policy_backend_applied', 'b1_transition_committed')]
    assert ledger.check_four_books(*books, run_id=run_id, invocation='fixture-1',
                                   session='b23-test', config='a' * 64, backend=22) == 1
    worker = stream.read(root / 'worker-events.jsonl')
    finals = stream.read(root / 'final-events.jsonl')
    issue, b1 = books[0][0]['facts'], books[3][0]['facts']
    observation = next(row['facts'] for row in worker if row['event'] == 'OBSERVATION_81D_ASSEMBLED'
                       and row['facts']['cutoff_ns'] == b1['cutoff_ns'])
    request_row = next(row for row in worker if row['event'] == 'CONTROL_REQUEST'
                       and row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP)
    request = deserialize_message(bytes.fromhex(request_row['facts']['request_cdr_hex']), Control.Request)
    ingress_fixture = stream.load('m1_e_ingress', 'test_local_training_ingress.py').source.__wrapped__()
    result = stream.reconstruct_selection(finals, worker, issue, observation, request,
        stream.stamp(ingress_fixture.life.barrier_stamp), run_id=run_id)
    assert result.status is CutoffStatus.READY
    assert result.receipt.receipt_key == observation['selected_receipt_key'] == b1['receipt_key']
    assert result.adjacent_receipt.receipt_key == observation['adjacent_receipt_key']


@pytest.mark.parametrize(('scenario', 'expected_commit'), [
    ('native_gate_normal', True),
    ('native_gate_admission_delay_one_tick', True),
    ('native_gate_policy_native_delay_one_tick', True),
    ('native_gate_receipt_delay_one_tick', False),
])
def test_delay_case_full_selection(tmp_path, monkeypatch, scenario, expected_commit):
    chain.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
    b1_path = tmp_path / 'b1_transition_committed.jsonl'
    assert b1_path.exists() is expected_commit
    if expected_commit:
        verify_selection(tmp_path, 'M1-FIXTURE')


def test_ack_delay_pair_full_selection(tmp_path, monkeypatch):
    monkeypatch.setenv('M1_BACKEND_SPLIT', '1')
    monkeypatch.setenv('M1_NATIVE_GATE', '1')
    pair = load('m1_e_ack_pair', 'b23_m1_ack_delay_pair.py')
    pair.test_ack_delay_with_independent_physics(tmp_path, monkeypatch)
    for ticks in (1, 2):
        verify_selection(tmp_path / str(ticks), 'B23_M1_FIXTURE')
