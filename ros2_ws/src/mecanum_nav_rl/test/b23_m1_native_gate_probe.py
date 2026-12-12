"""Probe offline tường minh: policy_step Python cùng ReceiptGate C++ thật.

Build bridge vào _b23/m1 trước khi gọi pytest trên file này. Transport,
physics, ACK và observation0 vẫn thuộc fixture; không phải Gazebo runtime.
"""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "m1_policy_chain", Path(__file__).with_name("test_b23_m1_policy_chain.py"))
chain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chain)


@pytest.mark.parametrize('scenario', ['native_gate_normal', 'native_gate_early', 'native_gate_bad_token', 'native_gate_missing_application', 'native_gate_duplicate', 'native_gate_conflict', 'native_gate_wrong_source_sequence', 'native_gate_cancel_late_ack', 'native_gate_zero_superseded', 'native_gate_r08_step', 'native_gate_r09a_step', 'native_gate_r09a_multi', 'native_gate_wrong_session',
                                      'native_gate_wrong_lifecycle', 'native_gate_wrong_publisher',
                                      'native_gate_wrong_config', 'native_gate_wrong_transition',
                                      'native_gate_wrong_source_instance', 'native_gate_lost_receipt',
                                      'native_gate_queue_writer_full', 'native_gate_queue_writer_error',
                                      'native_gate_queue_writer_0ms', 'native_gate_queue_writer_5ms',
                                      'native_gate_queue_writer_25ms', 'native_gate_queue_writer_100ms',
                                      'native_gate_receipt_delay_one_tick', 'native_gate_admission_delay_one_tick', 'native_gate_physics_gap', 'native_gate_contact_unhealthy', 'native_gate_contact_pulse',
                                      'native_gate_missing_scan', 'native_gate_noisy_stamp_skew',
                                      'native_gate_r02_ledger_lookup', 'native_gate_direct_fence',
                                      'native_gate_queue_writer_full_real_close',
                                      'native_gate_queue_writer_error_real_close',
                                      'native_gate_policy_native_delay_one_tick'])
def test_native_gate_policy_chain(tmp_path, monkeypatch, scenario):
    chain.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize('age_ns,expired', [
    (99_999_999, False), (100_000_000, False), (100_000_001, True),
])
def test_native_gate_watchdog_boundary(age_ns, expired):
    """Kiểm biên watchdog trực tiếp trên gate, không chạy backend plugin."""
    ingress = chain._load('m1_gate_boundary_ingress', 'test_local_training_ingress.py')
    gate = chain._load('m1_gate_boundary_helper', 'b23_m1_native_gate_helper.py').NativeGate()
    fixture = ingress.source.__wrapped__()
    try:
        anchor = fixture.receipt(1)
        assert gate.enqueue(anchor, fixture.clock.steady)
        assert gate.consume(fixture.clock.ros, fixture.clock.steady) == (2, 1)
        assert bool(gate.lib.m1_gate_watchdog(gate.ptr, fixture.clock.steady + age_ns)) is expired
    finally:
        gate.close()


@pytest.mark.parametrize('age_ns,fault', [
    (39_999_999, False), (40_000_000, True), (40_000_001, True),
])
def test_native_gate_admission_wait_boundary(age_ns, fault):
    """Đối chứng chờ admission cho POLICY đã enqueue; không giả làm ACK runtime."""
    ingress = chain._load('m1_gate_wait_ingress', 'test_local_training_ingress.py')
    gate = chain._load('m1_gate_wait_helper', 'b23_m1_native_gate_helper.py').NativeGate()
    fixture = ingress.source.__wrapped__()
    try:
        anchor = fixture.receipt(1)
        assert gate.enqueue(anchor, fixture.clock.steady)
        assert gate.consume(fixture.clock.ros, fixture.clock.steady) == (2, 1)
        assert gate.bind(1, 'fixture-transition', fixture.clock.ros,
                         fixture.clock.ros, fixture.clock.steady)
        receipt = fixture.receipt(2)
        receipt.source, receipt.source_instance_id, receipt.sequence = receipt.SOURCE_POLICY, 33, 1
        receipt.step_index, receipt.transition_id = 1, 'fixture-transition'
        receipt.header.stamp = ingress.stamp(fixture.clock.ros + 1)
        received_ns = fixture.clock.steady + 1
        assert gate.enqueue(receipt, received_ns)
        disposition, _ = gate.consume(fixture.clock.ros + 1, received_ns + age_ns)
        assert (disposition == 6) is fault
        assert gate.reason() == ('policy_admission_wait_expired' if fault else '')
    finally:
        gate.close()


@pytest.mark.parametrize('fault,reason', [
    ('session', 'session_or_config_mismatch'),
    ('config', 'session_or_config_mismatch'),
    ('publisher', 'final_publisher_instance_mismatch'),
    ('lifecycle', 'lifecycle_mismatch'),
    ('frame', 'frame_mismatch'),
    ('source_instance', 'safe_stop_identity_mismatch'),
    ('nonplanar', 'non_planar_command'),
])
def test_native_gate_rejects_identity_and_payload(fault, reason):
    """Bridge chuyển nguyên field receipt; session/config là transport fixture."""
    ingress = chain._load('m1_gate_identity_ingress', 'test_local_training_ingress.py')
    gate = chain._load('m1_gate_identity_helper', 'b23_m1_native_gate_helper.py').NativeGate()
    fixture = ingress.source.__wrapped__()
    try:
        anchor = fixture.receipt(1)
        assert gate.enqueue(anchor, fixture.clock.steady)
        assert gate.consume(fixture.clock.ros, fixture.clock.steady) == (2, 1)
        receipt = fixture.receipt(2)
        session, config = 'b23-test', 'a' * 64
        if fault == 'session':
            session = 'other-session'
        elif fault == 'config':
            config = 'b' * 64
        elif fault == 'publisher':
            receipt.final_publisher_instance_id = 56
        elif fault == 'lifecycle':
            receipt.reset_epoch += 1
        elif fault == 'frame':
            receipt.header.frame_id = 'wrong_frame'
        elif fault == 'source_instance':
            receipt.source_instance_id = 45
        elif fault == 'nonplanar':
            receipt.final_command.angular.x = 0.001
        assert gate.enqueue(receipt, fixture.clock.steady + 1, session=session, config=config)
        disposition, _ = gate.consume(fixture.clock.ros, fixture.clock.steady + 1)
        assert disposition == 6 and gate.reason() == reason
    finally:
        gate.close()


def test_native_gate_refuses_old_bridge_abi(monkeypatch):
    helper = chain._load('m1_gate_old_abi_helper', 'b23_m1_native_gate_helper.py')
    monkeypatch.setattr(helper.C, 'CDLL', lambda _: object())
    with pytest.raises(RuntimeError, match='Bridge ABI cũ'):
        helper.NativeGate()
