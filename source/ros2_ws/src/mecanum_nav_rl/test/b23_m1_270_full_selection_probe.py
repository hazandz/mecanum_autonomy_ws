"""Bảng M1 + bốn sổ + full receipt selection trên cùng policy fixture."""
import copy
import importlib.util
import json
import os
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


fixed = load('m1_selection_fixed_plan', 'b23_m1_fixed_plan_probe.py')
ledger = load('m1_selection_four_books', 'b23_m1_four_ledger_checker_probe.py')
stream = load('m1_selection_full_stream', 'b23_m1_full_stream_selection_probe.py')


@pytest.fixture(scope='session')
def plans():
    data = Path(os.environ['M1_PLAN_FILE']).read_bytes()
    assert data == fixed.plan_bytes()
    rows = json.loads(data)['cases']
    assert len(rows) == 270 and sum(row['expected'] == 'COMMIT' for row in rows) == 30
    return {row['scenario']: row for row in rows}


@pytest.mark.parametrize('scenario', [row['scenario'] for row in fixed.make_plan()['cases']])
def test_fixed_plan_full_selection(tmp_path, monkeypatch, plans, scenario):
    plan = plans[scenario]
    fixed.test_fixed_plan_policy_gate(tmp_path, monkeypatch, plans, scenario)
    if plan['expected'] != 'COMMIT':
        assert not (tmp_path / 'b1_transition_committed.jsonl').exists()
        return
    books = [stream.read(tmp_path / (name + '.jsonl')) for name in (
        'policy_adapter_issued', 'policy_final_published',
        'policy_backend_applied', 'b1_transition_committed')]
    assert ledger.check_four_books(*books, run_id='B23_M1_FIXTURE', invocation='fixture-1',
                                   session='b23-test', config='a' * 64, backend=22) == 1
    worker = stream.read(tmp_path / 'worker-events.jsonl')
    finals = stream.read(tmp_path / 'final-events.jsonl')
    issue, b1 = books[0][0]['facts'], books[3][0]['facts']
    observation = next(row['facts'] for row in worker if row['event'] == 'OBSERVATION_81D_ASSEMBLED'
                       and row['facts']['cutoff_ns'] == b1['cutoff_ns'])
    request_row = next(row for row in worker if row['event'] == 'CONTROL_REQUEST'
                       and row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP)
    request = deserialize_message(bytes.fromhex(request_row['facts']['request_cdr_hex']), Control.Request)
    ingress_fixture = stream.load('m1_matrix_ingress', 'test_local_training_ingress.py').source.__wrapped__()
    reset_barrier = stream.stamp(ingress_fixture.life.barrier_stamp)
    selection = stream.reconstruct_selection(finals, worker, issue, observation, request, reset_barrier,
        run_id='B23_M1_FIXTURE', invocation='fixture-1')
    assert selection.status is CutoffStatus.READY
    assert selection.receipt.receipt_key == observation['selected_receipt_key'] == b1['receipt_key']
    assert selection.adjacent_receipt.receipt_key == observation['adjacent_receipt_key']
    stream.require_b1_key(selection, b1)
    changed = copy.deepcopy(b1)
    other = next(row['facts']['publish_sequence'] for row in books[1]
                 if row['facts']['publish_sequence'] != selection.receipt.final_publish_sequence)
    changed['receipt_key'] = f'55:{other}'
    with pytest.raises(ValueError, match='B1 selected receipt differs'):
        stream.require_b1_key(selection, changed)
