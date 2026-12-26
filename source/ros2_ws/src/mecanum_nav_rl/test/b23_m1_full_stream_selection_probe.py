"""Đối chiếu selector core từ full Final + ingress trong một fixture M1."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest
from rclpy.serialization import deserialize_message
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
from mecanum_nav_rl.core.issued_command_cutoff import (
    CutoffStatus, IssuedCommandReceiptView, PolicyActionIssuance,
    ReceiptSource, ReceiptStreamBinding, select_final_issued_at_cutoff,
)
from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def stamp(value):
    return value.sec * 1_000_000_000 + value.nanosec


def reconstruct_selection(final_rows, received_rows, issue, observation, request, reset_barrier,
                          *, run_id='M1-FIXTURE', invocation='fixture-1', publisher_id=55,
                          session='b23-test', config='a' * 64):
    """Model test-only: join full publisher/ingress rồi gọi selector production."""
    if request.session_id != session or request.config_hash != config:
        raise ValueError('request binding mismatch')
    finals = {}
    for row in final_rows:
        if row['event'] != 'FINAL_PUBLISHED':
            continue
        if row.get('run_id') != run_id or row.get('invocation_id') != invocation or row.get('role') != 'final':
            raise ValueError('FINAL_PUBLISHED ownership mismatch')
        facts = row['facts']
        key = f"{facts['publisher_instance_id']}:{facts['publish_sequence']}"
        if key in finals:
            raise ValueError('duplicate FINAL_PUBLISHED key')
        finals[key] = deserialize_message(bytes.fromhex(facts['receipt_cdr_hex']), FinalIssuedCommandReceipt)
    identity = EpisodeLifecycleIdentity(*issue['identity'])
    phase_start = max(reset_barrier, stamp(request.action_barrier_stamp))
    views = []
    seen = set()
    for row in received_rows:
        if row['event'] != 'RECEIPT_RECEIVED':
            continue
        if row.get('run_id') != run_id or row.get('invocation_id') != invocation or row.get('role') != 'worker':
            raise ValueError('RECEIPT_RECEIVED ownership mismatch')
        facts = row['facts']
        msg = deserialize_message(bytes.fromhex(facts['message_cdr_hex']), FinalIssuedCommandReceipt)
        if stamp(msg.header.stamp) <= phase_start or facts['received_ns'] > observation['evaluation_steady_ns']:
            continue
        key = facts['receipt_key']
        if key in seen:
            raise ValueError('duplicate ingress key')
        seen.add(key)
        if key not in finals or finals[key] != msg:
            raise ValueError('ingress receipt missing/mismatched FINAL_PUBLISHED')
        if key != f'{msg.final_publisher_instance_id}:{msg.final_publish_sequence}':
            raise ValueError('ingress key mismatch')
        if (msg.episode_generation, msg.reset_epoch, msg.runtime_generation) != tuple(issue['identity']):
            raise ValueError('ingress lifecycle mismatch')
        if msg.source == msg.SOURCE_POLICY:
            source = ReceiptSource.POLICY
        elif msg.source == msg.SOURCE_SAFE_STOP:
            source = ReceiptSource.SAFE_STOP
        else:
            raise ValueError('ingress source is not admitted')
        views.append(IssuedCommandReceiptView(stamp(msg.header.stamp), msg.final_publisher_instance_id,
            msg.final_publish_sequence, source, msg.source_instance_id, msg.sequence, msg.step_index,
            msg.transition_id, identity, session, config,
            (msg.final_command.linear.x, msg.final_command.linear.y, msg.final_command.angular.z),
            facts['received_ns'], msg.header.frame_id, True))
    publisher = int(observation['selected_receipt_key'].split(':')[0])
    if publisher != publisher_id:
        raise ValueError('publisher binding mismatch')
    binding = ReceiptStreamBinding(publisher, session, config, identity, 'base_link')
    issuance = PolicyActionIssuance(issue['source_instance_id'], issue['sequence'], identity,
                                    issue['step_index'], issue['transition_id'])
    return select_final_issued_at_cutoff(tuple(views), binding=binding, issuance=issuance,
        cutoff_ros_ns=observation['cutoff_ns'], evaluation_ros_now_ns=observation['evaluation_ros_ns'],
        evaluation_steady_now_ns=observation['evaluation_steady_ns'], reset_barrier_ros_ns=reset_barrier,
        action_barrier_ros_ns=stamp(request.action_barrier_stamp), physical_scales=(.25, .2, .8))


def require_b1_key(selection, b1):
    if selection.status is not CutoffStatus.READY or selection.receipt.receipt_key != b1['receipt_key']:
        raise ValueError('B1 selected receipt differs or stream not ready')


def test_full_stream_selection_and_missing_boundary(tmp_path, monkeypatch):
    chain = load('m1_full_stream_chain', 'test_b23_m1_policy_chain.py')
    chain.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, 'native_gate_normal')
    worker = read(tmp_path / 'worker-events.jsonl')
    finals = read(tmp_path / 'final-events.jsonl')
    issue = read(tmp_path / 'policy_adapter_issued.jsonl')[0]['facts']
    b1 = read(tmp_path / 'b1_transition_committed.jsonl')[0]['facts']
    observation = next(row['facts'] for row in worker if row['event'] == 'OBSERVATION_81D_ASSEMBLED'
                       and row['facts']['cutoff_ns'] == b1['cutoff_ns'])
    control = next(row for row in worker if row['event'] == 'CONTROL_REQUEST'
                   and row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP)
    request = deserialize_message(bytes.fromhex(control['facts']['request_cdr_hex']), Control.Request)
    assert request.session_id == 'b23-test' and request.config_hash == 'a' * 64
    ingress_fixture = load('m1_full_stream_ingress', 'test_local_training_ingress.py').source.__wrapped__()
    reset_barrier = stamp(ingress_fixture.life.barrier_stamp)
    result = reconstruct_selection(finals, worker, issue, observation, request, reset_barrier)
    assert result.status is CutoffStatus.READY
    assert result.receipt.receipt_key == observation['selected_receipt_key'] == b1['receipt_key']
    assert result.adjacent_receipt.receipt_key == observation['adjacent_receipt_key']
    require_b1_key(result, b1)

    changed = copy.deepcopy(b1)
    changed['receipt_key'] = '55:17'
    with pytest.raises(ValueError, match='B1 selected receipt differs'):
        require_b1_key(result, changed)
    bad_binding = copy.deepcopy(request)
    bad_binding.config_hash = 'b' * 64
    with pytest.raises(ValueError, match='request binding mismatch'):
        reconstruct_selection(finals, worker, issue, observation, bad_binding, reset_barrier)
    bad_publisher = dict(observation, selected_receipt_key='56:18')
    with pytest.raises(ValueError, match='publisher binding mismatch'):
        reconstruct_selection(finals, worker, issue, bad_publisher, request, reset_barrier)
    selected_received = next(row['facts']['received_ns'] for row in worker
                             if row['event'] == 'RECEIPT_RECEIVED'
                             and row['facts']['receipt_key'] == b1['receipt_key'])
    boundary = dict(observation, evaluation_steady_ns=selected_received + 500_000_000)
    assert reconstruct_selection(finals, worker, issue, boundary, request, reset_barrier).status is CutoffStatus.READY
    stale = dict(observation, evaluation_steady_ns=selected_received + 500_000_001)
    assert reconstruct_selection(finals, worker, issue, stale, request, reset_barrier).status is CutoffStatus.REJECTED
    adjacent = observation['adjacent_receipt_key']
    no_final = [row for row in finals if row['event'] != 'FINAL_PUBLISHED'
                or f"{row['facts']['publisher_instance_id']}:{row['facts']['publish_sequence']}" != adjacent]
    with pytest.raises(ValueError, match='missing/mismatched FINAL_PUBLISHED'):
        reconstruct_selection(no_final, worker, issue, observation, request, reset_barrier)
    changed_ingress = copy.deepcopy(worker)
    row = next(row for row in changed_ingress if row['event'] == 'RECEIPT_RECEIVED'
               and row['facts']['receipt_key'] == adjacent)
    from rclpy.serialization import serialize_message
    mutated = deserialize_message(bytes.fromhex(row['facts']['message_cdr_hex']), FinalIssuedCommandReceipt)
    mutated.sequence += 1
    row['facts']['message_cdr_hex'] = serialize_message(mutated).hex()
    with pytest.raises(ValueError, match='missing/mismatched FINAL_PUBLISHED'):
        reconstruct_selection(finals, changed_ingress, issue, observation, request, reset_barrier)
    no_ingress = [row for row in worker if row['event'] != 'RECEIPT_RECEIVED'
                  or row['facts']['receipt_key'] != adjacent]
    pending = reconstruct_selection(finals, no_ingress, issue, observation, request, reset_barrier)
    assert pending.status is CutoffStatus.PENDING
    with pytest.raises(ValueError, match='stream not ready'):
        require_b1_key(pending, b1)
