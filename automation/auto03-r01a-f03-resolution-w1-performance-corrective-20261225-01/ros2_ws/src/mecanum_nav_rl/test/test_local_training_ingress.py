"""Regression ingress/producer thật với generated interfaces và I/O fakes."""
from dataclasses import fields, replace
import copy
import json
import math
from pathlib import Path
import threading
from types import SimpleNamespace as NS
import pytest
from builtin_interfaces.msg import Time
from nav_msgs.msg import Odometry
from sensor_msgs.msg import LaserScan
from rclpy.serialization import serialize_message
from mecanum_nav_rl_interfaces.msg import (SafetyLifecycleState, SimulationContactState,
    FinalIssuedCommandReceipt, LocalTrainingSafetyInput)
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
from mecanum_nav_rl.core.lifecycle_types import policy_transition_identity, EpisodeLifecycleIdentity
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import (
    B1SnapshotPending, BackendControlAck, BackendSessionIdentity, lifecycle_request_fields,
)
from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress, ReceivedNoisySample


def stamp(ns):
    return Time(sec=ns // 10**9, nanosec=ns % 10**9)


def test_ingress_lock_timing_is_emitted_after_release(source):
    import time

    f = source
    with f.ingress._timed_ingress_lock('test_section', {'sequence':7}):
        time.sleep(0.006)

    event, facts = next((event, facts) for event, facts in reversed(f.events)
        if event == 'INGRESS_LOCK_TIMING')
    assert event == 'INGRESS_LOCK_TIMING'
    assert facts['section'] == 'test_section'
    assert facts['identity'] == {'sequence':7}
    assert facts['lock_hold_ns'] >= 5_000_000
    assert f.ingress.lock.acquire(blocking=False)
    f.ingress.lock.release()


def test_r02b_one_shot_uses_real_paused_ingress_and_revoke(source):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    f.ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP, 2), publish_admission=False)
    f.ingress.pause_admission_publication()
    f.advance()
    sample = f.ingress.on_ground_truth(f.gt())
    f.sent.clear()
    worker = object.__new__(TrainingWorkerIO)
    worker.ingress = f.ingress
    worker.now = lambda: f.clock.steady
    worker.ros_now = lambda: f.clock.ros
    worker.emit = lambda *args: None
    seq = asyncio.run(worker.publish_r02b_post_ack_admission(sample, deadline_ns=f.clock.steady + 1_000_000))
    assert len(f.sent) == 1 and f.sent[0].sample_sequence == seq
    assert not f.ingress.admission_publication_enabled
    f.sent.clear()
    original_emit = f.ingress.emit
    def revoke(event, facts):
        if event == 'ADMISSION_BUILT':
            f.ingress.inhibit()
        original_emit(event, facts)
    f.ingress.emit = revoke
    with pytest.raises(RuntimeError, match='did not publish'):
        asyncio.run(worker.publish_r02b_post_ack_admission(sample, deadline_ns=f.clock.steady + 1_000_000))
    assert not f.sent


@pytest.mark.parametrize('replace_ack', [False, True])
def test_r02e_resume_checks_same_ack_after_real_enqueue_wait(source, replace_ack):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    ack = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    f.ingress.arm_pending(ack, publish_admission=False)
    held = LocalTrainingSafetyInput()
    held.sample_sequence = 11
    held.episode_generation, held.reset_epoch, held.runtime_generation = 1, 2, 3
    held.admission_token = [1] * 16
    worker = object.__new__(TrainingWorkerIO)
    worker.ingress = f.ingress
    worker._held_safety_input = held
    worker.safety_publisher = NS(publish=f.sent.append)
    worker.now = lambda: f.clock.steady
    worker.ros_now = lambda: f.clock.ros
    worker.deadline_ns = f.clock.steady + 100_000_000
    worker.last_clock_ns = f.clock.ros
    worker.last_clock_advance_ns = f.clock.steady
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.expected_paused = False
    worker.emit = lambda *_: None
    worker.descriptor = {'session_id':'b23-test', 'backend_instance_id':22,
        'coordinator_ingress_instance_id':11}
    rows = []
    worker.read_native_r02e_rows = lambda: rows
    async def pause(_seconds):
        f.advance(1_000_000)
        if replace_ack:
            f.ingress.pending_ack = f.ack(Control.Request.OP_BIND_PENDING_STEP, 3)
        rows.append({'kind':'B23_SAFETY_INPUT_ENQUEUED', 'fields':{
            'session':'b23-test','backend':'22','ingress':'11',
            'sample':'11','receive_ns':str(f.clock.steady)}})
    worker.pause = pause
    if replace_ack:
        with pytest.raises(RuntimeError, match='pending context changed'):
            asyncio.run(worker.release_r02e_prebind_input_before_admission(
                held_sample=held, ack=ack, deadline_ns=worker.deadline_ns))
        assert f.ingress.pending_ack is not ack
        assert not f.ingress.admission_publication_enabled
    else:
        asyncio.run(worker.release_r02e_prebind_input_before_admission(
            held_sample=held, ack=ack, deadline_ns=worker.deadline_ns))
        assert f.ingress.admission_publication_enabled
    assert f.sent[-1] is held


@pytest.fixture
def source():
    root = Path(__file__).resolve().parents[4]
    profile = json.loads((root / 'ros2_ws/src/mecanum_nav_rl/config/v3/resolved/sim_train_local_training_soak.resolved.json').read_text())['training']['local_training']
    clock = NS(ros=1_000_000_000, steady=2_000_000_000)
    sent, events = [], []
    identity = BackendSessionIdentity('b23-test', 'a' * 64, 'b' * 64, 11, 22)
    ingress = LocalTrainingIngress(identity, profile, final_publisher_id=55, policy_source_id=33,
        safe_stop_source_id=44, safety_publish=sent.append, emit=lambda event, data: events.append((event, data)),
        now_ns=lambda: clock.steady, now_ros_ns=lambda: clock.ros)
    life = SafetyLifecycleState()
    life.header.frame_id, life.header.stamp = 'b2_training_arena', stamp(900_000_000)
    life.barrier_stamp = stamp(900_000_000)
    life.sequence, life.episode_generation, life.reset_epoch, life.runtime_generation = 3, 1, 2, 3
    life.primary_state, life.barrier_state, life.motion_permitted = life.PRIMARY_ACTIVE, life.BARRIER_READY, True
    ingress.bind_lifecycle(life); ingress.reset_noise(2026102900)

    def gt(ns=None):
        value = Odometry()
        value.header.frame_id, value.child_frame_id = 'world', 'base_link'
        value.header.stamp = stamp(clock.ros if ns is None else ns)
        value.pose.pose.orientation.w = 1.
        value.pose.pose.position.x, value.pose.pose.position.z = 0.2, 0.1
        value.twist.twist.linear.x, value.twist.twist.linear.y = 0.02, -0.03
        return value

    def backend(ns=None, iteration=1, sequence=1):
        value = SimulationContactState()
        value.header.frame_id, value.header.stamp = 'b2_training_arena', stamp(clock.ros if ns is None else ns)
        value.schema_version = value.SCHEMA_VERSION
        value.session_id, value.config_hash, value.backend_instance_id = 'b23-test', 'a' * 64, 22
        value.episode_generation, value.reset_epoch, value.runtime_generation = 1, 2, 3
        value.status_sequence, value.physics_iteration = sequence, iteration
        value.coverage_complete, value.contact_source_healthy = True, True
        value.required_collision_mask = value.observed_collision_mask = 3
        return value

    def ack(operation, request_sequence=1):
        req, res = Control.Request(), Control.Response()
        req.schema_version, res.schema_version = req.SCHEMA_VERSION, res.RESPONSE_SCHEMA_VERSION
        req.operation, req.request_sequence = operation, request_sequence
        req.session_id, req.config_hash, req.asset_manifest_sha256 = 'b23-test', 'a' * 64, 'b' * 64
        req.coordinator_ingress_instance_id, req.expected_backend_instance_id = 11, 22
        res.request_sequence, res.backend_instance_id = request_sequence, 22
        res.result, res.reason_code = res.RESULT_APPLIED, res.REASON_NONE
        req.expected_binding_revision, res.binding_revision, res.applied_binding_revision = 4, 5, 5
        res.applied_physics_iteration, res.applied_sim_stamp = 1, stamp(clock.ros - 10_000_000)
        if operation == req.OP_CONFIRM_OBSERVATION0:
            for key, value in lifecycle_request_fields(life).items(): setattr(req, key, value)
            req.selected_zero_final_publisher_instance_id = req.adjacent_boundary_final_publisher_instance_id = 55
            req.selected_zero_final_publish_sequence, req.adjacent_boundary_final_publish_sequence = 1, 2
            req.observation0_cutoff = stamp(950_000_000)
        else:
            req.pending_step_index = req.pending_source_sequence = 1
            req.pending_transition_id = policy_transition_identity(identity=EpisodeLifecycleIdentity(1, 2, 3),
                session_id='b23-test', source_instance_id=33, source_sequence=1, step_index=1).transition_id
            req.action_barrier_stamp = stamp(990_000_000)
            res.pending_admission_token = [7] * 16
        return BackendControlAck(serialize_message(req), serialize_message(res), clock.steady)

    def receipt(sequence=1):
        value = FinalIssuedCommandReceipt()
        value.header.frame_id, value.header.stamp = 'base_link', stamp(clock.ros)
        value.source, value.source_instance_id, value.sequence = value.SOURCE_SAFE_STOP, 44, sequence
        value.final_publisher_instance_id, value.final_publish_sequence = 55, sequence
        value.episode_generation, value.reset_epoch, value.runtime_generation = 1, 2, 3
        return value

    def advance(ns=10_000_000): clock.ros += ns; clock.steady += ns
    return NS(ingress=ingress, clock=clock, sent=sent, events=events, life=life,
              gt=gt, backend=backend, ack=ack, receipt=receipt, advance=advance)


def test_noisy_output_has_no_ground_truth_reference_and_keeps_source_stamp(source):
    f = source; result = f.ingress.on_ground_truth(f.gt())
    assert isinstance(result, ReceivedNoisySample)
    assert set(field.name for field in fields(result)) == {'output', 'received_steady_ns', 'lifecycle'}
    assert result.output.snapshot.timestamp_ns == f.clock.ros
    noisy = result.output.snapshot.measurement
    assert noisy is not None and noisy.vy_mps != -0.03  # Profile N0 thật có noise.
    assert not hasattr(noisy, 'ground_truth') and not f.sent
    assert f.ingress.on_ground_truth(f.gt()) is None
    assert len(f.ingress.noisy_samples) == 1
    modified = f.gt(); modified.pose.pose.position.x = 4.
    with pytest.raises(ValueError, match='same stamp changed bytes'):
        f.ingress.on_ground_truth(modified)


def test_ground_truth_clock_catchup_keeps_original_receive_timestamp(source):
    f = source
    original_received_ns = f.clock.steady - 5_000_000
    sample = f.ingress.on_ground_truth(f.gt(),
        received_steady_ns=original_received_ns)
    assert sample.received_steady_ns == original_received_ns
    event = next(data for name, data in f.events if name == 'SAMPLE_RECEIVED')
    assert event['steady_ns'] == original_received_ns


def test_backend_physics_pair_keeps_original_dds_receive_timestamp(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    backend = f.backend(iteration=1, sequence=1)
    original_received_ns = f.clock.steady - 5_000_000

    f.ingress.on_backend(backend, received_steady_ns=original_received_ns)

    pair = f.ingress.physics_pairs[-1]
    assert pair.backend_received_steady_ns == original_received_ns
    assert f.ingress.ros_time_at_receive(original_received_ns) == f.clock.ros


def test_final_receipt_pairs_original_receive_time_with_source_ros_stamp(source):
    f = source
    receipt = f.receipt()
    original_received_ns = f.clock.steady - 5_000_000

    accepted = f.ingress.on_receipt(receipt, received_ns=original_received_ns)

    assert accepted.received_steady_ns == original_received_ns
    assert f.ingress.ros_time_at_receive(original_received_ns) == f.clock.ros


def test_duplicate_unpaused_backend_stamp_keeps_both_status_identities(source):
    f = source
    first = f.backend(iteration=283, sequence=1975)
    second = f.backend(iteration=283, sequence=1976)
    second.fault_flags = second.FAULT_CONTEXT
    second.local_zero_override = True
    second.actuator_inhibited = True

    f.ingress.on_backend(first)
    with pytest.raises(ValueError, match='unpaused status duplicate physics stamp'):
        f.ingress.on_backend(second)

    event = next(data for name, data in f.events if name == 'PHYSICS_STATUS_DUPLICATE')
    assert event['status_sequence'] == 1976
    assert event['physics_iteration'] == 283
    assert event['stamp_ns'] == f.clock.ros
    assert event['received_steady_ns'] == f.clock.steady
    assert event['status_sequence_previous'] == 1975
    assert event['physics_iteration_previous'] == 283
    assert event['stamp_ns_previous'] == f.clock.ros
    assert event['fault_flags'] == second.FAULT_CONTEXT
    assert event['local_zero_override'] is True
    assert event['actuator_inhibited'] is True


def test_ground_truth_event_sink_does_not_hold_backend_ingress_lock(source):
    """A slow evidence sink cannot block the independent physics-status reader."""
    f = source
    event_entered = threading.Event()
    release_event = threading.Event()
    backend_finished = threading.Event()

    def blocking_emit(event, facts):
        if event == 'SAMPLE_RECEIVED':
            event_entered.set()
            release_event.wait(1.0)
        f.events.append((event, facts))

    f.ingress.emit = blocking_emit
    gt_thread = threading.Thread(target=f.ingress.on_ground_truth, args=(f.gt(),))
    gt_thread.start()
    assert event_entered.wait(1.0)

    def receive_backend():
        f.ingress.on_backend(f.backend(iteration=1, sequence=1))
        backend_finished.set()

    backend_thread = threading.Thread(target=receive_backend)
    backend_thread.start()
    try:
        progressed_while_sink_blocked = backend_finished.wait(0.05)
    finally:
        release_event.set()
        gt_thread.join(1.0)
        backend_thread.join(1.0)

    assert progressed_while_sink_blocked, (
        'backend callback waited for synchronous GroundTruth event I/O under the shared ingress lock')
    assert not gt_thread.is_alive() and not backend_thread.is_alive()


def test_ground_truth_records_shared_ingress_lock_wait(source):
    """A delayed GroundTruth callback exposes real lock contention for diagnosis."""
    f = source
    entered = threading.Event()
    completed = threading.Event()
    f.ingress.lock.acquire()

    def receive_ground_truth():
        entered.set()
        f.ingress.on_ground_truth(f.gt())
        completed.set()

    worker = threading.Thread(target=receive_ground_truth, name='oracle-lock-regression')
    worker.start()
    try:
        assert entered.wait(1.0)
        assert not completed.wait(0.1)
    finally:
        f.ingress.lock.release()
        worker.join(1.0)

    assert completed.is_set() and not worker.is_alive()
    event = next(data for name, data in f.events if name == 'ORACLE_INGRESS_LOCK_WAIT')
    assert event['lock_wait_ns'] >= 5_000_000
    assert event['thread_name'] == 'oracle-lock-regression'
    assert event['thread_native_id'] > 0


@pytest.mark.parametrize('complete_on', ['backend', 'ground_truth'])
def test_physics_pair_evidence_is_emitted_after_ingress_lock_is_released(source, complete_on):
    f = source; ingress = f.ingress
    ingress._reset_pair_trace_state = {'remaining':1, 'remaining_oracle_locks':1}
    pair_records = []
    notifications = []

    def notify(iteration, stamp_ns):
        assert (iteration, stamp_ns) == (1, f.clock.ros)
        assert not ingress.lock._is_owned()
        assert ingress.physics_pairs[-1].iteration == 1
        assert not pair_records
        notifications.append(1)

    ingress.physics_pair_ready_callback = notify

    def emit(event, facts):
        if event == 'RESET_ORACLE_POST_LOCK_TIMING':
            assert not ingress.lock._is_owned()
        if event == 'PHYSICS_PAIR':
            acquired = threading.Event()

            def acquire_ingress_lock():
                with ingress.lock:
                    acquired.set()

            observer = threading.Thread(target=acquire_ingress_lock)
            observer.start(); observer.join(timeout=0.5)
            assert not observer.is_alive(), 'PHYSICS_PAIR evidence blocked the ingress lock'
            assert acquired.is_set(), 'PHYSICS_PAIR evidence ran while ingress lock was held'
            pair_records.append(facts)
        f.events.append((event, facts))

    ingress.emit = emit
    status = f.backend(iteration=1, sequence=1)
    if complete_on == 'backend':
        ingress.on_ground_truth(f.gt())
        ingress.on_backend(status)
    else:
        ingress.on_backend(status)
        ingress.on_ground_truth(f.gt())

    assert len(ingress.physics_pairs) == len(pair_records) == 1
    assert notifications == [1]
    assert pair_records[0]['iteration'] == 1
    assert pair_records[0]['reset_trace_retained_steady_ns'] > 0
    assert ingress._reset_pair_trace_state == {'remaining':0, 'remaining_oracle_locks':0}
    lock_trace = next(data for event, data in f.events if event == 'ORACLE_INGRESS_LOCK_WAIT')
    assert lock_trace['source_stamp_ns'] == f.clock.ros
    post = next(data for event, data in f.events if event == 'RESET_ORACLE_POST_LOCK_TIMING')
    assert post['source_stamp_ns'] == f.clock.ros
    assert post['post_start_ns'] <= post['notify_done_ns'] <= post['lock_log_done_ns'] <= post['deferred_done_ns'] <= post['flush_done_ns'] <= post['pair_done_ns']
    assert post['post_cpu_start_ns'] <= post['notify_cpu_done_ns'] <= post['lock_log_cpu_done_ns'] <= post['deferred_cpu_done_ns'] <= post['flush_cpu_done_ns'] <= post['pair_cpu_done_ns']
    assert pair_records[0]['stamp_ns'] == f.clock.ros
    assert len(pair_records[0]['oracle_sha256']) == 64
    assert len(pair_records[0]['backend_sha256']) == 64
    assert pair_records[0]['oracle_frame_id'] == 'world'
    assert pair_records[0]['oracle_child_frame_id'] == 'base_link'
    assert pair_records[0]['body_twist'] == [0.02, -0.03, 0.0]


@pytest.mark.parametrize('complete_on', ['backend', 'ground_truth'])
def test_physics_pair_notify_failure_keeps_evidence_and_inhibits(source, complete_on):
    f=source
    f.ingress._reset_pair_trace_state={'remaining':1, 'remaining_oracle_locks':1}
    def failed_notify(iteration, stamp_ns):
        assert not f.ingress.lock._is_owned()
        raise RuntimeError('loop closed')
    f.ingress.physics_pair_ready_callback=failed_notify
    status=f.backend(iteration=1,sequence=1)
    if complete_on=='backend':
        f.ingress.on_ground_truth(f.gt())
        invoke=lambda:f.ingress.on_backend(status)
    else:
        f.ingress.on_backend(status)
        invoke=lambda:f.ingress.on_ground_truth(f.gt())
    with pytest.raises(ValueError,match='physics pair notification failed'):
        invoke()
    assert [data['iteration'] for name,data in f.events if name=='PHYSICS_PAIR']==[1]
    assert f.ingress.fault.startswith('physics pair notification failed')
    assert f.ingress.admission_state==LocalTrainingSafetyInput.ADMISSION_INHIBITED


def test_physics_pair_notify_does_not_mask_original_backend_error(source):
    f=source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.physics_pair_ready_callback=lambda *_:pytest.fail('must not replace original error')
    def fail_original(_message): raise RuntimeError('original callback failed')
    f.ingress.r08_selected_application_callback=fail_original
    with pytest.raises(RuntimeError,match='original callback failed'):
        f.ingress.on_backend(f.backend(iteration=1,sequence=1))
    assert [data['iteration'] for name,data in f.events if name=='PHYSICS_PAIR']==[1]


def test_pending_ack_requires_new_sample_before_build_and_publish(source):
    f = source; ingress = f.ingress
    ingress.on_ground_truth(f.gt())
    ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    ingress.arm_pending(pending)
    old = next(iter(ingress.noisy_samples.values()))
    ingress._publish_safety(old)
    assert not f.sent
    f.advance(); sample = ingress.on_ground_truth(f.gt())
    assert len(f.sent) == 1
    value = f.sent[0]
    assert value.schema_version == 2 and bytes(value.admission_token) == bytes([7] * 16)
    assert value.header.stamp == stamp(sample.output.snapshot.timestamp_ns)
    assert list(value.measured_twist) == [sample.output.snapshot.measurement.vx_mps,
        sample.output.snapshot.measurement.vy_mps, sample.output.snapshot.measurement.wz_radps]
    events = [event for event, _ in f.events]
    assert events.index('SAMPLE_RECEIVED', events.index('ADMISSION_SAMPLE_REJECTED')) < events.index('ADMISSION_BUILT') < events.index('ADMISSION_PUBLISHED')
    built = next(data for event, data in f.events if event == 'ADMISSION_BUILT')
    assert built['sample_received_ns'] > built['ack_observed_ns']
    assert value.observation0_final_publish_sequence == 1
    assert not hasattr(value, 'pose')


def test_dds_queue_delay_still_expires_safety_admission_at_receive_freshness_limit(source):
    f = source; ingress = f.ingress
    ingress.on_ground_truth(f.gt())
    ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    ingress.arm_pending(pending)
    f.advance(261_000_000)
    stale_receive_ns = pending.observed_steady_ns + 1

    ingress.on_ground_truth(f.gt(), received_steady_ns=stale_receive_ns)

    assert not f.sent
    rejected = next(data for event, data in f.events
        if event == 'ADMISSION_SAMPLE_REJECTED'
        and data.get('reason') == 'stale dual-clock freshness while admission is open')
    assert rejected['steady_age_ns'] == f.clock.steady - stale_receive_ns
    assert rejected['max_age_ns'] == 250_000_000


def test_pending_admission_can_freeze_atomically_on_first_post_ack_sample(source):
    f = source; ingress = f.ingress
    ingress.on_ground_truth(f.gt())
    ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    ingress.arm_pending(pending, freeze_after_first=True)

    f.advance(); first = ingress.on_ground_truth(f.gt())
    assert first is not None
    assert len(f.sent) == 1
    assert ingress.frozen_policy_admission_sequence == f.sent[0].sample_sequence
    assert ingress.last_published_sample_sequence == f.sent[0].sample_sequence
    assert ingress.admission_publication_enabled is False

    f.advance(); second = ingress.on_ground_truth(f.gt())
    assert second is not None
    assert len(f.sent) == 1
    frozen = next(fields for event, fields in f.events
        if event == 'ADMISSION_PUBLICATION_FROZEN')
    assert frozen['sample_sequence'] == f.sent[0].sample_sequence
    assert frozen['ack_observed_ns'] == pending.observed_steady_ns
    assert frozen['lifecycle'] == EpisodeLifecycleIdentity(1, 2, 3)


def test_pending_admission_can_remain_closed_until_runner_orders_prebind_input(source):
    f = source; ingress = f.ingress
    ingress.on_ground_truth(f.gt())
    ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    ingress.arm_pending(pending, publish_admission=False)
    f.advance(); held = ingress.on_ground_truth(f.gt())
    assert held is not None and not f.sent
    assert ingress.pending_ack is pending
    assert ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    assert ingress.admission_publication_enabled is False

    ingress.resume_admission_publication()
    f.advance(); fresh = ingress.on_ground_truth(f.gt())
    assert fresh is not None and len(f.sent) == 1
    assert f.sent[0].header.stamp == stamp(fresh.output.snapshot.timestamp_ns)
    assert list(f.sent[0].measured_twist) == [fresh.output.snapshot.measurement.vx_mps,
        fresh.output.snapshot.measurement.vy_mps, fresh.output.snapshot.measurement.wz_radps]
    assert bytes(f.sent[0].admission_token) == bytes([7] * 16)


def test_resume_pending_admission_requires_bound_open_step(source):
    with pytest.raises(ValueError, match='cannot resume admission publication'):
        source.ingress.resume_admission_publication()


def test_pending_requires_observation0_and_real_b1_uuid(source):
    f = source
    with pytest.raises(ValueError, match='observation0/token'):
        f.ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP))


@pytest.mark.parametrize('zero_only', [False, True])
def test_closing_input_needs_no_admission_token_or_observation0(source, zero_only):
    f = source; f.ingress.inhibit(zero_only=zero_only)
    f.ingress.on_ground_truth(f.gt())
    assert len(f.sent) == 1
    value = f.sent[0]
    assert not any(value.admission_token)
    assert value.observation0_final_publish_sequence == 0
    assert value.admission_state == (value.ADMISSION_ZERO_ONLY if zero_only else value.ADMISSION_INHIBITED)
    assert value.header.stamp == stamp(f.clock.ros)


def test_stale_sensor_admission_is_dropped_while_inhibited_then_fresh_sample_publishes(source):
    f = source
    stale = f.ingress.on_ground_truth(f.gt())
    f.ingress.inhibit()
    max_age_ns = f.ingress.profile['odometry_max_age_ms'] * 1_000_000
    f.advance(max_age_ns + 1)

    f.ingress._publish_safety(stale)

    assert not f.sent
    assert f.ingress.fault is None
    rejected = [(name, facts) for name, facts in f.events
                if name == 'ADMISSION_SAMPLE_REJECTED'
                and facts.get('reason') == 'stale dual-clock freshness while admission is closed']
    assert len(rejected) == 1, rejected
    facts = rejected[0][1]
    assert facts['ros_age_ns'] == max_age_ns + 1
    assert facts['steady_age_ns'] == max_age_ns + 1
    assert facts['max_age_ns'] == max_age_ns

    fresh = f.ingress.on_ground_truth(f.gt())
    assert fresh is not None
    assert len(f.sent) == 1
    assert f.sent[0].admission_state == f.sent[0].ADMISSION_INHIBITED


def test_stale_sensor_during_policy_open_is_rejected_and_ingress_recovers(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    f.ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP, 2), publish_admission=False)
    f.advance()
    f.ingress.resume_admission_publication()
    f.ingress.on_ground_truth(f.gt())
    sent_before_stale = len(f.sent)
    stale = f.gt(ns=f.clock.ros + 10_000_000)
    f.advance(f.ingress.profile['odometry_max_age_ms'] * 1_000_000 + 20_000_000)
    stale_sample = f.ingress.on_ground_truth(stale)

    assert stale_sample is not None
    assert len(f.sent) == sent_before_stale
    assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    assert f.ingress.fault is None
    rejected = [(name, facts) for name, facts in f.events
                if name == 'ADMISSION_SAMPLE_REJECTED'
                and facts.get('reason') == 'stale dual-clock freshness while admission is open']
    assert len(rejected) == 1, rejected
    assert rejected[0][1]['admission_state'] == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    assert rejected[0][1]['ros_age_ns'] > rejected[0][1]['max_age_ns']
    assert rejected[0][1]['steady_age_ns'] <= rejected[0][1]['max_age_ns']

    f.advance(1)
    fresh = f.ingress.on_ground_truth(f.gt())
    assert fresh is not None
    assert len(f.sent) == sent_before_stale + 1
    assert f.sent[-1].admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN


@pytest.mark.parametrize('order', ['oracle_first', 'status_first'])
def test_physics_pair_uses_exact_source_stamp_and_real_status_iteration(source, order):
    f = source
    methods = ((f.ingress.on_ground_truth, f.gt()), (f.ingress.on_backend, f.backend()))
    for method, value in methods if order == 'oracle_first' else reversed(methods): method(value)
    pair = f.ingress.physics_pairs[-1]
    assert pair.iteration == 1 and pair.stamp_ns == f.clock.ros
    assert pair.oracle_bytes == serialize_message(f.gt())
    assert pair.backend_bytes == serialize_message(f.backend())
    assert pair.oracle_received_steady_ns == f.clock.steady
    f.advance(); f.ingress.on_backend(f.backend(iteration=3, sequence=2))
    with pytest.raises(ValueError, match='iteration missing or gap'):
        f.ingress.on_ground_truth(f.gt())
    diagnostic = [facts for event, facts in f.events
        if event == 'PHYSICS_ITERATION_JOIN_GAP']
    assert diagnostic == [{
        'expected_iteration': 2,
        'last_joined_iteration': 1,
        'received_iteration': 3,
        'status_sequence': 2,
        'stamp_ns': 1_010_000_000,
        'oracle_received_steady_ns': f.clock.steady,
        'backend_received_steady_ns': f.clock.steady,
        'pending_oracle_stamps_ns': [],
        'pending_backend_stamps_ns': [],
        'steady_ns': f.clock.steady,
    }]


def test_status_cannot_supply_or_invent_oracle_iteration(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.clock.steady += 1
    f.ingress.on_backend(f.backend(f.clock.ros + 1))
    assert not f.ingress.physics_pairs


def test_exact_physics_join_fails_closed_when_oracle_iteration_is_absent(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend(iteration=1, sequence=1))
    f.advance()
    f.ingress.on_backend(f.backend(iteration=2, sequence=2))
    f.advance()
    f.ingress.on_backend(f.backend(iteration=3, sequence=3))

    with pytest.raises(ValueError, match='physics iteration missing or gap'):
        f.ingress.on_ground_truth(f.gt())

    gap = next(data for event, data in f.events
        if event == 'PHYSICS_ITERATION_JOIN_GAP')
    assert gap['expected_iteration'] == 2
    assert gap['last_joined_iteration'] == 1
    assert gap['received_iteration'] == 3
    assert gap['pending_backend_stamps_ns'] == [1_010_000_000]
    assert gap['pending_oracle_stamps_ns'] == []


def test_receipt_replay_keeps_original_bytes_receive_time_and_sequence(source):
    from rclpy.serialization import deserialize_message
    f = source
    first = f.receipt()
    first_bytes = serialize_message(first)
    one = f.ingress._on_receipt_wire(first, first_bytes, received_ns=f.clock.steady)
    f.advance()
    # Phát lại chính bytes cũ, không tạo receipt mới bằng thời gian hiện tại.
    original = deserialize_message(first_bytes, FinalIssuedCommandReceipt)
    assert f.ingress._on_receipt_wire(original, first_bytes, received_ns=f.clock.steady) is None
    assert len(f.ingress.receipts) == 1 and f.ingress.receipts[0] is one
    changed = copy.deepcopy(original); changed.final_command.linear.x = 0.1
    with pytest.raises(ValueError, match='same publication key changed bytes'):
        f.ingress._on_receipt_wire(changed, serialize_message(changed), received_ns=f.clock.steady)


def test_receipt_clock_deferral_preserves_original_receive_timestamp(source):
    f = source
    original_received_ns = f.clock.steady - 5_000_000
    accepted = f.ingress.on_receipt(f.receipt(), received_ns=original_received_ns)
    assert accepted.received_steady_ns == original_received_ns
    assert [name for name, _ in f.events if name == 'RECEIPT_RECEIVED'] == ['RECEIPT_RECEIVED']


def test_safe_stop_receipt_revokes_locally_published_pending_policy_admission(source):
    f = source
    ingress = f.ingress
    ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP))

    ingress.on_receipt(f.receipt())

    assert ingress.pending_ack is not None  # Keep the in-flight B1 transaction identity.
    assert ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
    assert ingress.admission_publication_enabled is True
    assert [name for name, _ in f.events if name == 'POLICY_ADMISSION_REVOKED_BY_SAFE_STOP'] == [
        'POLICY_ADMISSION_REVOKED_BY_SAFE_STOP']

    f.advance()
    ingress.on_ground_truth(f.gt())
    assert f.sent[-1].admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED


def test_ingress_still_rejects_future_receipt_without_worker_clock_catchup(source):
    f = source
    future = f.receipt()
    future.header.stamp = stamp(f.clock.ros + 1)
    with pytest.raises(ValueError, match='receipt source timestamp rollback or future'):
        f.ingress.on_receipt(future)


def test_late_join_receipt_accepts_first_retained_sequence(source):
    f = source
    accepted = f.ingress.on_receipt(f.receipt(2))
    assert accepted.final_publish_sequence == 2
    assert tuple(f.ingress.receipts) == (accepted,)
    assert not [name for name, _ in f.events if name == 'RECEIPT_COALESCED_GAP']


def test_receipt_coalesced_gap_is_recorded_and_latest_receipt_is_accepted(source):
    f = source
    first = f.ingress.on_receipt(f.receipt(1))
    f.advance()
    latest = f.ingress.on_receipt(f.receipt(3))
    assert latest.final_publish_sequence == 3
    assert tuple(f.ingress.receipts) == (first, latest)
    gap = [data for name, data in f.events if name == 'RECEIPT_COALESCED_GAP']
    assert gap == [{'previous_sequence': 1, 'accepted_sequence': 3, 'missing_count': 1,
                    'publisher_instance_id': 55, 'steady_ns': f.clock.steady}]


def test_coalesced_receipt_gap_retires_unjoinable_applications_without_counting_them(source):
    f = source
    f.ingress.on_receipt(f.receipt(1))
    status = f.backend(iteration=2, sequence=2)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 2
    status.applied_physics_iteration = 2
    status.applied_sim_stamp = stamp(f.clock.ros)
    f.ingress.on_backend(status)
    assert list(f.ingress._unresolved_applications) == [2]

    accepted = f.ingress.on_receipt(f.receipt(3))

    assert accepted.final_publish_sequence == 3
    assert not f.ingress._unresolved_applications
    unjoinable = [data for name, data in f.events
                  if name == 'NATIVE_APPLICATION_UNJOINABLE_RECEIPT_COALESCED']
    assert len(unjoinable) == 1, f.events
    assert unjoinable[0]['unmatched_final_publish_sequence'] == 2
    assert unjoinable[0]['accepted_receipt_sequence'] == 3
    assert unjoinable[0]['status_cdr_hex']
    assert not [name for name, _ in f.events if name == 'NATIVE_APPLICATION_JOINED']
    assert not [name for name, _ in f.events if name == 'policy_backend_applied']
    assert f.ingress.application_for_receipt(accepted) is None


def test_b1_does_not_commit_when_exact_policy_receipt_was_not_observed(source):
    from collections import deque
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending
    f = source; chain = b1_runtime_chain(f)
    policy_receipt = next(item for item in f.ingress.receipts
                          if item.final_publish_sequence == 3)
    f.ingress.receipts = deque(item for item in f.ingress.receipts
                               if item.final_publish_sequence != policy_receipt.final_publish_sequence)
    f.ingress._receipt_views.pop(policy_receipt.final_publish_sequence)
    f.ingress._receipt_bytes.pop(policy_receipt.final_publish_sequence)

    with pytest.raises((ValueError, B1SnapshotPending)):
        chain.b1.commit_step(chain.cutoff)

    assert not chain.b1.committer.committed
    assert not [name for name, _ in f.events if name == 'b1_transition_committed']


def test_receipt_non_monotonic_sequence_still_fails_closed(source):
    f = source
    f.ingress.on_receipt(f.receipt(2))
    with pytest.raises(ValueError, match='source/order/context mismatch'):
        f.ingress.on_receipt(f.receipt(1))


def test_scan_replay_does_not_refresh_receive_age(source):
    f = source; scan = LaserScan()
    scan.header.frame_id, scan.header.stamp = 'lidar_frame', stamp(f.clock.ros)
    scan.range_min, scan.range_max = 0.1, 8.
    scan.angle_min, scan.angle_max = -math.pi, math.pi
    scan.angle_increment = 2 * math.pi / 499
    scan.ranges = [float('inf')] * 500
    f.ingress.on_scan(scan); first = f.ingress.scans[f.clock.ros]
    f.advance(); f.ingress.on_scan(scan)
    assert f.ingress.scans[first.stamp_ns] is first


def test_ingress_pairs_ros_clock_with_the_original_steady_receive_timestamp(source):
    f = source
    scan = LaserScan()
    scan.header.frame_id, scan.header.stamp = 'lidar_frame', stamp(f.clock.ros)
    scan.range_min, scan.range_max = 0.1, 8.
    scan.angle_min, scan.angle_max = -math.pi, math.pi
    scan.angle_increment = 2 * math.pi / 499
    scan.ranges = [float('inf')] * 500

    f.ingress.on_scan(scan)
    first = f.ingress.scans[f.clock.ros]
    assert f.ingress.ros_time_at_receive(first.received_steady_ns) == f.clock.ros

    f.advance(120_000_000)
    f.ingress.on_scan(scan)
    assert f.ingress.ros_time_at_receive(first.received_steady_ns) == 1_000_000_000
    next_scan = copy.deepcopy(scan)
    next_scan.header.stamp = stamp(f.clock.ros)
    f.ingress.on_scan(next_scan)
    second = f.ingress.scans[f.clock.ros]
    assert second.received_steady_ns > first.received_steady_ns
    assert f.ingress.ros_time_at_receive(second.received_steady_ns) == f.clock.ros
    with pytest.raises(ValueError, match='receive steady timestamp is invalid'):
        f.ingress.ros_time_at_receive(-1)
    with pytest.raises(ValueError, match='paired ROS clock.*unavailable'):
        f.ingress.ros_time_at_receive(second.received_steady_ns + 1)


def test_context_change_revokes_pending_and_flushes_sensor_pair_buffers(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    f.ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP, 2))
    f.life.sequence += 1; f.life.runtime_generation += 1
    f.life.barrier_stamp = stamp(f.clock.ros)
    f.ingress.bind_lifecycle(f.life)
    assert f.ingress.pending_ack is f.ingress.observation0_ack is None
    assert not f.ingress.noisy_samples and not f.ingress.scans and not f.ingress.physics_pairs
    assert not f.ingress.admission_publication_enabled


def test_native_applied_pending_ack_can_lead_lagging_client_ros_clock(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))

    ack = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    response = ack.response
    response.applied_physics_iteration = 2
    response.applied_sim_stamp = stamp(f.clock.ros + 10_000_000)
    ack = BackendControlAck(ack.request_bytes, serialize_message(response), ack.observed_steady_ns)

    # Native APPLIED identifies its actual Physics application.  The separate
    # ROS /clock callback may still be one publication behind that iteration.
    assert f.ingress.arm_pending(ack) is None
    assert f.ingress.pending_ack.response.applied_physics_iteration == 2
    assert stamp(f.clock.ros + 10_000_000) == f.ingress.pending_ack.response.applied_sim_stamp
    assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN


def b1_runtime_chain(f, before_reset_commit=None, stop_after_observation0=False, commit_runner=None):
    """Dữ liệu biên I/O xác định; gọi ingress, assembler và transaction B1 thật."""
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import LocalTrainingB1Adapter
    from mecanum_nav_rl.tasks.scenario_artifact import ScenarioArtifactLoader
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyState
    root = Path(__file__).resolve().parents[4]
    asset = json.loads((root/'artifacts/simulation/roadmap_b_b2/asset_manifest.json').read_text())
    artifact = ScenarioArtifactLoader(expected_gazebo_world_name=asset['world_id'],
        expected_world_file_sha256=asset['world_file_sha256']).load(
            (root/'ros2_ws/src/mecanum_nav_rl/scenarios/local_training/B2_SOAK_V1.json').read_text())
    transform = NS(transform=NS(translation=NS(x=-0.031765, y=0., z=0.14),
                                    rotation=NS(x=0., y=0., z=0., w=1.)))
    b1 = LocalTrainingB1Adapter(f.ingress, artifact, asset, scan_transform=lambda: transform,
                               emit=lambda name, data: f.events.append((name, data)))
    b1.begin_reset()

    def scan():
        msg = LaserScan()
        msg.header.frame_id, msg.header.stamp = 'lidar_frame', stamp(f.clock.ros)
        msg.range_min, msg.range_max = 0.1, 8.
        msg.angle_min, msg.angle_max = -math.pi, math.pi
        msg.angle_increment = (msg.angle_max - msg.angle_min) / 499
        msg.ranges = [float('inf')] * 500
        return msg

    def physics(iteration, applied=0):
        f.ingress.on_ground_truth(f.gt())
        msg = f.backend(iteration=iteration, sequence=iteration)
        if applied:
            msg.applied_receipt_valid = True
            msg.applied_final_publisher_instance_id, msg.applied_final_publish_sequence = 55, applied
            msg.applied_physics_iteration, msg.applied_sim_stamp = iteration, stamp(f.clock.ros)
        f.ingress.on_backend(msg)
        return msg

    f.ingress.on_receipt(f.receipt(1))
    f.advance(); physics(1, 1); f.ingress.on_scan(scan())
    if before_reset_commit is not None:
        before_reset_commit(f)
    reset_cutoff = f.clock.ros
    f.advance(); physics(f.ingress.physics_pairs[-1].iteration + 1 if stop_after_observation0 else 2)
    f.ingress.on_receipt(f.receipt(3 if stop_after_observation0 else 2))
    if commit_runner is not None:
        return NS(b1=b1, observation0=commit_runner(f,b1))
    observation0, selected_zero = b1.commit_observation0(reset_cutoff)
    raw = f.ack(Control.Request.OP_CONFIRM_OBSERVATION0)
    req = raw.request; req.observation0_cutoff = stamp(reset_cutoff)
    req.selected_zero_final_publish_sequence = selected_zero.receipt.final_publish_sequence
    req.adjacent_boundary_final_publish_sequence = selected_zero.adjacent_receipt.final_publish_sequence
    confirmed = BackendControlAck(serialize_message(req), raw.response_bytes, raw.observed_steady_ns)
    f.ingress.confirm_observation0(confirmed)
    if stop_after_observation0:
        return NS(b1=b1, observation0=observation0)
    token = b1.begin_step()
    f.advance(); physics(3)
    pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    req = pending.request; req.action_barrier_stamp = stamp(f.clock.ros)
    pending = BackendControlAck(serialize_message(req), pending.response_bytes, pending.observed_steady_ns)
    f.ingress.arm_pending(pending)
    envelope = CommandEnvelope()
    envelope.header.frame_id, envelope.header.stamp = 'base_link', stamp(f.clock.ros)
    envelope.source, envelope.source_instance_id, envelope.sequence = envelope.SOURCE_POLICY, 33, 1
    envelope.episode_generation, envelope.reset_epoch, envelope.runtime_generation = 1, 2, 3
    envelope.twist.linear.x, envelope.twist.linear.y, envelope.twist.angular.z = 0.1, -0.1, 0.2
    issued = []
    issued.append(copy.deepcopy(envelope))  # Biên publisher giả trả về thành công.
    b1.record_issuance(issued[-1], action_barrier_ns=f.clock.ros)
    f.advance(); physics(4, 3)
    receipt = f.receipt(3)
    receipt.source, receipt.source_instance_id, receipt.sequence, receipt.step_index = receipt.SOURCE_POLICY, 33, 1, 1
    receipt.transition_id = token.transition_id
    receipt.final_command.linear.x, receipt.final_command.linear.y, receipt.final_command.angular.z = 0.05, -0.04, 0.08
    f.ingress.on_receipt(receipt)
    for iteration in range(5, 14):
        f.advance(); physics(iteration)
    cutoff = f.clock.ros
    f.ingress.on_scan(scan())
    f.advance()
    adjacent = copy.deepcopy(receipt)
    adjacent.header.stamp, adjacent.final_publish_sequence = stamp(f.clock.ros), 4
    f.ingress.on_receipt(adjacent)
    state = SafetyState()
    state.header.frame_id, state.header.stamp = 'base_link', stamp(cutoff)
    state.state, state.reset_epoch, state.runtime_generation = state.STATE_NORMAL, 2, 3
    state.command_valid = state.motion_permitted = True
    state.active_command_source = state.COMMAND_SOURCE_POLICY
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    f.ingress.register_safety_publication(state, source_instance_id=44)
    f.ingress.on_safety_state(state)
    return NS(b1=b1, cutoff=cutoff, observation0=observation0, zero_selection=selected_zero,
              token=token, envelope=envelope, transform=transform, state=state)


def test_real_ingress_b1_reset_then_policy_commit_retains_81d_and_true_dt(source):
    import numpy as np
    f = source; chain = b1_runtime_chain(f)
    result = chain.b1.commit_step(chain.cutoff)
    assert chain.observation0.shape == result.observation.shape == (81,)
    assert chain.observation0.dtype == result.observation.dtype == np.float32
    assert not result.observation.flags.writeable
    assert result.transition_identity == chain.token
    assert result.lifecycle_result.snapshot.step_index == 1
    assert not result.termination.terminated and not result.termination.truncated
    assert list(result.observation[-3:]) == list(np.asarray([0.2, -0.2, 0.1], dtype=np.float32))
    assert result.command_history == tuple(float(v) for v in result.observation[-3:])
    assert result.reward.terms.time == pytest.approx(-0.1 * 0.12)
    names = [name for name, _ in f.events]
    assert names.count('policy_adapter_issued') == names.count('policy_backend_applied') == names.count('b1_transition_committed') == 1
    with pytest.raises(ValueError, match='no actual issuance'):
        chain.b1.commit_step(chain.cutoff)
    assert [name for name, _ in f.events].count('b1_transition_committed') == 1


def test_b1_policy_commit_does_not_hold_live_ingress_lock_during_task_compute(source, monkeypatch):
    """B1 computes from its pinned view while backend/status callbacks keep entering."""
    f = source
    chain = b1_runtime_chain(f)
    original = chain.b1._goal_settle_sample_sequence
    observed = {}

    def prove_live_ingress_available(*args, **kwargs):
        acquired = threading.Event()

        def acquire_live_ingress():
            with f.ingress.lock:
                acquired.set()

        callback = threading.Thread(target=acquire_live_ingress)
        callback.start()
        try:
            observed['available_during_commit'] = acquired.wait(timeout=0.1)
        finally:
            callback.join(timeout=0.5)
        assert not callback.is_alive(), 'B1 left a callback blocked on the live ingress lock'
        return original(*args, **kwargs)

    monkeypatch.setattr(chain.b1, '_goal_settle_sample_sequence', prove_live_ingress_available)
    result = chain.b1.commit_step(chain.cutoff)

    assert observed['available_during_commit'] is True
    assert result.transition_identity == chain.token
    assert chain.b1.committer.committed


@pytest.mark.parametrize('stale_input', ['backend_state', 'noisy_odometry'])
def test_b1_skips_expired_old_cutoff_then_commits_fresh_later_policy_cutoff(source, stale_input):
    """A stale pair is pending evidence; it cannot hide the next fresh applied cutoff."""
    from mecanum_nav_rl_interfaces.msg import SafetyState
    f = source; chain = b1_runtime_chain(f)
    if stale_input == 'backend_state':
        f.clock.steady += 210_000_000
        expected_pending = 'joined backend state receive age expired'
    else:
        sample = f.ingress.noisy_samples[chain.cutoff]
        max_age_ns = f.ingress.profile['odometry_max_age_ms'] * 1_000_000
        f.ingress.noisy_samples[chain.cutoff] = replace(
            sample, received_steady_ns=f.clock.steady - max_age_ns - 1)
        expected_pending = 'joined noisy odometry freshness age expired'
    with pytest.raises(B1SnapshotPending, match=expected_pending):
        chain.b1.commit_step(chain.cutoff)
    assert not chain.b1.committer.committed

    # Publish a fresh backend/oracle/scan pair where the native application
    # selects the already-issued policy receipt. Then supply its adjacent
    # post-cutoff receipt and let the same production B1 path commit.
    f.clock.ros += 10_000_000
    f.clock.steady += 10_000_000
    f.ingress.on_ground_truth(f.gt())
    status = f.backend(iteration=14, sequence=14)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 4
    status.applied_physics_iteration = 14
    status.applied_sim_stamp = stamp(f.clock.ros)
    f.ingress.on_backend(status)
    scan = LaserScan()
    scan.header.frame_id, scan.header.stamp = 'lidar_frame', stamp(f.clock.ros)
    scan.range_min, scan.range_max = 0.1, 8.
    scan.angle_min, scan.angle_max = -math.pi, math.pi
    scan.angle_increment = 2 * math.pi / 499
    scan.ranges = [float('inf')] * 500
    f.ingress.on_scan(scan)
    cutoff = f.clock.ros
    safety = SafetyState()
    safety.header.frame_id, safety.header.stamp = 'base_link', stamp(cutoff)
    safety.state, safety.reset_epoch, safety.runtime_generation = safety.STATE_NORMAL, 2, 3
    safety.command_valid = safety.motion_permitted = True
    safety.active_command_source = safety.COMMAND_SOURCE_POLICY
    f.ingress.register_safety_publication(safety, source_instance_id=44)
    f.ingress.on_safety_state(safety)
    f.advance()
    adjacent = f.receipt(5)
    adjacent.source = adjacent.SOURCE_POLICY
    adjacent.source_instance_id, adjacent.sequence, adjacent.step_index = 33, 1, 1
    adjacent.transition_id = chain.token.transition_id
    adjacent.final_command.linear.x, adjacent.final_command.linear.y = 0.05, -0.04
    adjacent.final_command.angular.z = 0.08
    f.ingress.on_receipt(adjacent)
    result = chain.b1.commit_step(cutoff)
    assert result.transition_identity == chain.token
    assert chain.b1.committer.committed


def test_b1_treats_expired_noisy_odometry_cutoff_as_pending_not_transaction_fault(source):
    """A retained cutoff whose odometry ages out must not abort newer cutoffs."""
    f = source; chain = b1_runtime_chain(f)
    sample = f.ingress.noisy_samples[chain.cutoff]
    max_age_ns = f.ingress.profile['odometry_max_age_ms'] * 1_000_000
    f.ingress.noisy_samples[chain.cutoff] = replace(
        sample, received_steady_ns=f.clock.steady - max_age_ns - 1)

    with pytest.raises(B1SnapshotPending, match='joined noisy odometry freshness age expired'):
        chain.b1._joined(chain.cutoff)
    assert not chain.b1.committer.committed

    # Malformed future receive time remains a hard source fault, not pending.
    f.ingress.noisy_samples[chain.cutoff] = replace(
        sample, received_steady_ns=f.clock.steady + 1)
    with pytest.raises(ValueError, match='future timestamps are invalid'):
        chain.b1._joined(chain.cutoff)
    assert not chain.b1.committer.committed


@pytest.mark.parametrize('missing', ['scan', 'noisy', 'physics', 'safety'])
def test_b1_missing_real_input_never_creates_transition_or_reward(source, missing):
    f = source; chain = b1_runtime_chain(f)
    if missing == 'scan': f.ingress.scans.clear()
    if missing == 'noisy': f.ingress.noisy_samples.clear()
    if missing == 'physics': f.ingress.physics_pairs.clear()
    if missing == 'safety':
        f.ingress.safety_state = None
        f.ingress.safety_states.clear()
    with pytest.raises(ValueError): chain.b1.commit_step(chain.cutoff)
    assert not chain.b1.committer.committed
    assert 'b1_transition_committed' not in [name for name, _ in f.events]


def test_b1_native_application_is_required_separately_from_publication(source):
    from dataclasses import replace
    from rclpy.serialization import deserialize_message
    from collections import deque
    f = source; chain = b1_runtime_chain(f)
    changed = []
    for pair in f.ingress.physics_pairs:
        status = deserialize_message(pair.backend_bytes, SimulationContactState)
        if status.applied_final_publish_sequence == 3:
            status.applied_receipt_valid = False
            status.applied_final_publisher_instance_id = status.applied_final_publish_sequence = 0
            status.applied_physics_iteration = 0; status.applied_sim_stamp = Time()
        changed.append(replace(pair, backend_bytes=serialize_message(status)))
    f.ingress.physics_pairs = deque(changed, maxlen=64)
    # The ingress ledger is the authoritative native-application record too;
    # remove it to model an actually missing application, rather than only
    # corrupting the separate rolling physics-pair view.
    f.ingress._application_bytes.pop(3)
    with pytest.raises(ValueError, match='native application'):
        chain.b1.commit_step(chain.cutoff)
    assert not chain.b1.committer.committed


def test_b1_application_proof_survives_physics_pair_window_eviction(source):
    """A real application remains provable after its oracle join ages out."""
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    f = source; chain = b1_runtime_chain(f)
    receipt = next(item for item in f.ingress.receipts
        if item.source is ReceiptSource.POLICY and item.final_publish_sequence == 3)
    assert receipt.final_publish_sequence in f.ingress._application_bytes
    application_pair = next(pair for pair in f.ingress.physics_pairs
        if pair.iteration == 4)
    assert application_pair.stamp_ns <= chain.cutoff

    # Advance only the production ingress with non-applying native pairs until
    # the bounded 64-pair oracle/status window evicts the applied POLICY pair.
    # Keep this test's view explicitly bounded: production now retains the
    # longer reset/contact continuity window independently of that ledger.
    from collections import deque
    f.ingress.physics_pairs = deque(f.ingress.physics_pairs, maxlen=f.ingress.CAPACITY)
    for iteration in range(14, 80):
        f.advance()
        f.ingress.on_ground_truth(f.gt())
        f.ingress.on_backend(f.backend(iteration=iteration, sequence=iteration))
    assert len(f.ingress.physics_pairs) == f.ingress.CAPACITY
    assert all(pair.iteration != application_pair.iteration for pair in f.ingress.physics_pairs)
    assert receipt.final_publish_sequence in f.ingress._application_bytes

    status = chain.b1._prove_application(receipt, chain.cutoff)
    assert status.applied_receipt_valid and not status.local_zero_override
    assert status.applied_final_publisher_instance_id == receipt.final_publisher_instance_id
    assert status.applied_final_publish_sequence == receipt.final_publish_sequence
    assert status.applied_physics_iteration == application_pair.iteration
    assert status.applied_sim_stamp == status.header.stamp
    applied_stamp_ns = status.applied_sim_stamp.sec * 1_000_000_000 + status.applied_sim_stamp.nanosec
    with pytest.raises(B1SnapshotPending, match='native application'):
        chain.b1._prove_application(receipt, applied_stamp_ns - 1)


def test_policy_application_lookup_joins_exact_receipt_and_native_status(source):
    from copy import deepcopy
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    f = source
    receipt = FinalIssuedCommandReceipt()
    receipt.header.frame_id, receipt.header.stamp = 'base_link', stamp(f.clock.ros)
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 1, 2, 3
    receipt.source, receipt.source_instance_id, receipt.sequence = receipt.SOURCE_POLICY, 33, 1
    receipt.step_index = 1
    receipt.transition_id = policy_transition_identity(
        identity=EpisodeLifecycleIdentity(1, 2, 3), session_id='b23-test',
        source_instance_id=33, source_sequence=1, step_index=1).transition_id
    receipt.final_publisher_instance_id, receipt.final_publish_sequence = 55, 7
    receipt.final_command.linear.x = 0.25
    retained = f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    application_notifications = []
    f.ingress.application_ready_callback = lambda key, received: application_notifications.append(
        (key, received))

    status = f.backend(iteration=7, sequence=7)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 7
    status.applied_physics_iteration = 7
    status.applied_sim_stamp = stamp(f.clock.ros)
    f.ingress.on_backend(status)

    assert application_notifications == [(7, f.clock.steady)]

    application = f.ingress.policy_application_for_receipt(receipt)
    assert retained.source.name == 'POLICY'
    assert application is not None
    assert application['received_ns'] == f.clock.steady
    assert application['state'].applied_final_publisher_instance_id == 55
    assert application['state'].applied_final_publish_sequence == 7
    assert application['state'].applied_physics_iteration == 7
    assert f.ingress.application_for_receipt(receipt) is None  # SAFE_STOP-only proof stays strict.

    wrong_identity = deepcopy(receipt)
    wrong_identity.runtime_generation += 1
    assert f.ingress.policy_application_for_receipt(wrong_identity) is None
    wrong_key = deepcopy(receipt)
    wrong_key.final_publish_sequence += 1
    assert f.ingress.policy_application_for_receipt(wrong_key) is None


def test_b1_contact_continuity_survives_cutoff_after_more_than_old_pair_window(source):
    """Reset-to-cutoff continuity remains available across a delayed cutoff."""
    f = source; chain = b1_runtime_chain(f)
    first_contact_iteration = chain.b1.last_contact_iteration
    assert first_contact_iteration == 1

    # Model the bounded wait for a production cutoff while the 100 Hz world
    # continues to deliver complete, consecutive physics/oracle pairs.
    for iteration in range(14, 114):
        f.advance()
        f.ingress.on_ground_truth(f.gt())
        f.ingress.on_backend(f.backend(iteration=iteration, sequence=iteration))

    assert len(f.ingress.physics_pairs) == 113
    assert f.ingress.physics_pairs[0].iteration == 1
    looked_up = []
    lookup = f.ingress.physics_pair_for_iteration
    f.ingress.physics_pair_for_iteration = lambda iteration: (
        looked_up.append(iteration) or lookup(iteration))
    chain.b1._observe_contact(f.clock.ros)
    assert looked_up == list(range(2, 114))
    assert chain.b1.last_contact_iteration == 113
    assert chain.b1.contact.state.source_healthy is True
    assert chain.b1.contact.state.contact_active is False


def test_b1_changed_transform_or_backend_fault_never_uses_fallback(source):
    f = source; chain = b1_runtime_chain(f)
    chain.transform.transform.translation.x = 0.5
    with pytest.raises(ValueError, match='transform differs'):
        chain.b1.commit_step(chain.cutoff)
    assert not chain.b1.committer.committed


def test_safety_endpoint_change_cannot_supply_health_for_b1(source):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    with pytest.raises(ValueError, match='matching actual producer'):
        f.ingress.on_safety_state(SafetyState())
    assert f.ingress.safety_state is None


def test_application_ledger_joins_delayed_receipt_once_with_original_receive_time(source):
    f = source; chain = b1_runtime_chain(f)
    records = [data for name, data in f.events if name == 'policy_backend_applied']
    assert len(records) == 1
    assert records[0]['publish_sequence'] == 3
    assert records[0]['transition_id'] == chain.token.transition_id
    assert records[0]['iteration'] == 4
    assert records[0]['status_received_ns'] < f.clock.steady
    assert not f.ingress._unresolved_applications
    assert not [name for name, _ in f.events
        if name == 'B23_APPLIED_STATUS_CALLBACK'], (
            'per-physics duplicate application diagnostics must not compete with '
            'the exact application ledger in the hot status callback')
    chain.b1.commit_step(chain.cutoff)
    assert len([name for name, _ in f.events if name == 'policy_backend_applied']) == 1


def test_reapplication_of_same_final_key_is_not_a_second_application_fact(source):
    f = source; b1_runtime_chain(f)
    state = f.backend(iteration=14, sequence=14)
    state.applied_receipt_valid = True
    state.applied_final_publisher_instance_id, state.applied_final_publish_sequence = 55, 3
    state.applied_physics_iteration, state.applied_sim_stamp = 14, stamp(f.clock.ros)
    with pytest.raises(ValueError, match='applied more than once'):
        f.ingress.on_backend(state)
    assert len([name for name, _ in f.events if name == 'policy_backend_applied']) == 1


def test_receipt_clock_rollback_cannot_be_hidden_by_phase_window(source):
    f = source
    f.ingress.on_receipt(f.receipt(1))
    old = f.receipt(2); old.header.stamp = stamp(f.clock.ros - 1)
    with pytest.raises(ValueError, match='timestamp rollback'):
        f.ingress.on_receipt(old)
    assert len(f.ingress.receipts) == 1


def test_safety_receiver_uses_jazzy_message_only_and_keeps_replay_receive_age(source):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState(); state.header.frame_id = 'base_link'; state.header.stamp = stamp(f.clock.ros)
    f.ingress.register_safety_publication(state, source_instance_id=44)
    f.ingress.on_safety_state(state)
    received = f.ingress.safety_received_ns
    f.advance(); f.ingress.on_safety_state(state)
    assert f.ingress.safety_received_ns == received
    changed = copy.deepcopy(state); changed.motion_permitted = True
    with pytest.raises(ValueError, match='matching actual producer'):
        f.ingress.on_safety_state(changed)


def test_safety_receive_evidence_sink_does_not_block_physics_ingress(source):
    import threading
    from mecanum_nav_rl_interfaces.msg import SafetyState

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    f.ingress.register_safety_publication(state, source_instance_id=44)
    event_entered, release_event, oracle_finished = (
        threading.Event(), threading.Event(), threading.Event())

    def blocking_emit(event, facts):
        if event == 'SAFETY_STATE_RECEIVED':
            event_entered.set()
            release_event.wait(1.0)
        f.events.append((event, facts))

    f.ingress.emit = blocking_emit
    safety_thread = threading.Thread(target=f.ingress.on_safety_state, args=(state,))
    safety_thread.start()
    assert event_entered.wait(1.0)
    producer_lock_available = f.ingress._safety_publication_lock.acquire(blocking=False)
    if producer_lock_available:
        f.ingress._safety_publication_lock.release()
    oracle_thread = threading.Thread(target=lambda: (
        f.ingress.on_ground_truth(f.gt()), oracle_finished.set()))
    oracle_thread.start()
    try:
        progressed_without_sink = oracle_finished.wait(0.05)
    finally:
        release_event.set()
        safety_thread.join(1.0)
        oracle_thread.join(1.0)

    assert progressed_without_sink, (
        'Safety evidence output held the shared lock needed by physics ingress')
    assert producer_lock_available, (
        'Safety evidence output held producer serialization after receive state update')
    assert not safety_thread.is_alive() and not oracle_thread.is_alive()


def test_safety_publication_evidence_sink_does_not_block_physics_ingress(source):
    import threading
    from mecanum_nav_rl_interfaces.msg import SafetyState

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    event_entered, release_event, oracle_finished = (
        threading.Event(), threading.Event(), threading.Event())

    def blocking_emit(event, facts):
        if event == 'SAFETY_PUBLICATION_BOUND':
            event_entered.set()
            release_event.wait(1.0)
        f.events.append((event, facts))

    f.ingress.emit = blocking_emit
    publication_thread = threading.Thread(target=f.ingress.register_safety_publication,
        kwargs={'msg':state, 'source_instance_id':44})
    publication_thread.start()
    assert event_entered.wait(1.0)
    oracle_thread = threading.Thread(target=lambda: (
        f.ingress.on_ground_truth(f.gt()), oracle_finished.set()))
    oracle_thread.start()
    try:
        progressed_without_sink = oracle_finished.wait(0.05)
    finally:
        release_event.set()
        publication_thread.join(1.0)
        oracle_thread.join(1.0)

    assert progressed_without_sink, (
        'Safety publication evidence output held the shared lock needed by physics ingress')
    assert not publication_thread.is_alive() and not oracle_thread.is_alive()


def test_safety_publication_payload_serialization_does_not_hold_ingress_lock(source, monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as ingress_module

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    lock_states = []
    original_serialize = ingress_module.serialize_message
    original_payload = ingress_module.safety_payload_bytes

    def checked_serialize(message):
        if isinstance(message, SafetyState):
            lock_states.append(('cdr', f.ingress.lock._is_owned()))
        return original_serialize(message)

    def checked_payload(message):
        lock_states.append(('semantic', f.ingress.lock._is_owned()))
        return original_payload(message)

    monkeypatch.setattr(ingress_module, 'serialize_message', checked_serialize)
    monkeypatch.setattr(ingress_module, 'safety_payload_bytes', checked_payload)
    f.ingress.register_safety_publication(state, source_instance_id=44)

    assert lock_states == [('cdr', False), ('semantic', False)]


def test_safety_publication_serialization_does_not_hold_callback_or_ingress_lock(source, monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as ingress_module

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    lock_states = []
    publishes = []
    original_serialize = ingress_module.serialize_message
    original_payload = ingress_module.safety_payload_bytes

    def is_locked(lock):
        if lock.acquire(blocking=False):
            lock.release()
            return False
        return True

    def observe_locks(stage):
        lock_states.append((stage, f.ingress.lock._is_owned(),
            is_locked(f.ingress._safety_publication_lock)))

    def checked_serialize(message):
        if isinstance(message, SafetyState):
            observe_locks('cdr')
        return original_serialize(message)

    def checked_payload(message):
        observe_locks('semantic')
        return original_payload(message)

    monkeypatch.setattr(ingress_module, 'serialize_message', checked_serialize)
    monkeypatch.setattr(ingress_module, 'safety_payload_bytes', checked_payload)
    f.ingress.publish_safety_state(state, publish=publishes.append, source_instance_id=44)

    assert publishes == [state]
    assert lock_states == [('cdr', False, False), ('semantic', False, False)]


def test_receipt_evidence_sink_does_not_block_physics_ingress(source):
    import threading

    f = source
    receipt = f.receipt()
    event_entered, release_event, oracle_finished = (
        threading.Event(), threading.Event(), threading.Event())

    def blocking_emit(event, facts):
        if event == 'RECEIPT_RECEIVED':
            event_entered.set()
            release_event.wait(1.0)
        f.events.append((event, facts))

    f.ingress.emit = blocking_emit
    receipt_thread = threading.Thread(target=f.ingress.on_receipt, args=(receipt,))
    receipt_thread.start()
    assert event_entered.wait(1.0)
    oracle_thread = threading.Thread(target=lambda: (
        f.ingress.on_ground_truth(f.gt()), oracle_finished.set()))
    oracle_thread.start()
    try:
        progressed_without_sink = oracle_finished.wait(0.05)
    finally:
        release_event.set()
        receipt_thread.join(1.0)
        oracle_thread.join(1.0)

    assert progressed_without_sink, (
        'Receipt evidence output held the shared lock needed by physics ingress')
    assert not receipt_thread.is_alive() and not oracle_thread.is_alive()


def test_ground_truth_safety_publish_is_revoke_linearization_barrier(source):
    f = source
    entered, release = threading.Event(), threading.Event()
    published = []
    original_emit = f.ingress.emit

    def observe_emit(event, facts):
        if event == 'INGRESS_LOCK_TIMING' and facts.get('section') == 'admission_publication':
            assert not f.ingress.lock._is_owned()
        original_emit(event, facts)

    f.ingress.emit = observe_emit

    def slow_publish(message):
        entered.set()
        assert release.wait(2.0)
        published.append(copy.deepcopy(message))

    f.ingress.publish = slow_publish
    f.ingress.admission_publication_enabled = True
    producer = threading.Thread(target=lambda: f.ingress.on_ground_truth(f.gt()))
    producer.start()
    assert entered.wait(1.0), 'GroundTruth callback did not reach Safety publisher'
    publication_holds_ingress_lock = not f.ingress.lock.acquire(blocking=False)
    if not publication_holds_ingress_lock:
        f.ingress.lock.release()
    assert publication_holds_ingress_lock, (
        'publication must be linearized under the same lock as admission revoke')

    revoke_done = threading.Event()
    revoker = threading.Thread(target=lambda: (f.ingress.inhibit(), revoke_done.set()))
    revoker.start()
    try:
        assert not revoke_done.wait(0.03), 'revoke completed before in-flight publication returned'
    finally:
        release.set()
        producer.join(1.0)
        revoker.join(1.0)
    assert not producer.is_alive() and not revoker.is_alive()
    assert revoke_done.is_set()
    assert len(published) == 1
    assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
    timing = [facts for event, facts in f.events if event == 'INGRESS_LOCK_TIMING'
        and facts.get('section') == 'admission_publication']
    assert len(timing) == 1
    assert timing[0]['lock_hold_ns'] >= 5_000_000
    assert timing[0]['lock_wait_started_ns'] <= timing[0]['lock_acquired_ns'] < timing[0]['lock_released_ns']


def test_ground_truth_safety_wait_does_not_refresh_sample_freshness(source):
    f = source
    f.ingress.admission_publication_enabled = True
    producer, _, release, producer_errors = _start_blocked_admission_build(f, inhibit=False)
    source_stamp = f.clock.ros
    received_stamp = f.clock.steady
    try:
        f.advance(300_000_000)
    finally:
        release.set()
        producer.join(1.0)
    assert not producer.is_alive()
    assert not producer_errors
    assert not f.sent
    rejected = [facts for name, facts in f.events if name == 'ADMISSION_SAMPLE_REJECTED']
    assert rejected[-1]['reason'] == 'sample became stale while waiting for Safety publication'
    assert rejected[-1]['source_ros_ns'] == source_stamp
    assert rejected[-1]['received_steady_ns'] == received_stamp


def test_safety_publish_records_provenance_before_concurrent_dds_receive(source):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from mecanum_nav_rl_interfaces.msg import SafetyState

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    published = threading.Event()
    receiver_ready = threading.Event()
    oracle_progressed = threading.Event()
    receive_could_enter_early = []

    def receive():
        assert published.wait(2)
        entered = f.ingress.lock.acquire(blocking=False)
        receive_could_enter_early.append(entered)
        if entered:
            f.ingress.lock.release()
        f.ingress.on_ground_truth(f.gt())
        oracle_progressed.set()
        receiver_ready.set()
        f.ingress.on_safety_state(copy.deepcopy(state))

    def publish(message):
        assert message is state
        assert not f.ingress._safety_publications
        published.set()
        assert oracle_progressed.wait(2), (
            'slow DDS publication blocked independent GroundTruth ingress')
        assert receiver_ready.wait(2)

    with ThreadPoolExecutor(max_workers=1) as executor:
        received = executor.submit(receive)
        f.ingress.publish_safety_state(state, publish=publish, source_instance_id=44)
        received.result(timeout=2)

    assert receive_could_enter_early == [True], (
        'DDS publish must not hold the shared physics-ingress lock')
    assert oracle_progressed.is_set()
    assert f.ingress.safety_state == state
    newer = copy.deepcopy(state)
    newer.motion_permitted = True

    def failed_publish(_message):
        raise RuntimeError('DDS publish failed')

    with pytest.raises(RuntimeError, match='DDS publish failed'):
        f.ingress.publish_safety_state(newer, publish=failed_publish, source_instance_id=44)
    with pytest.raises(ValueError, match='matching actual producer'):
        f.ingress.on_safety_state(newer)


def test_paused_pose_bytes_require_native_reset_ack_and_never_create_noisy_tick(source):
    f = source
    f.life.sequence += 1
    f.life.barrier_state, f.life.motion_permitted = f.life.BARRIER_NON_READY, False
    f.ingress.bind_lifecycle(f.life)
    f.ingress.on_ground_truth(f.gt())
    state = f.backend(); state.paused, state.actuator_inhibited = True, True
    f.ingress.on_backend(state)
    req, res = Control.Request(), Control.Response()
    req.schema_version = res.schema_version = 2
    req.operation, req.request_sequence, res.request_sequence = req.OP_PREPARE_RESET_PAUSE, 9, 9
    req.session_id, req.config_hash, req.asset_manifest_sha256 = 'b23-test', 'a'*64, 'b'*64
    req.coordinator_ingress_instance_id, req.expected_backend_instance_id = 11, 22
    req.final_publisher_instance_id, req.pause_fence_final_publish_sequence = 55, 20
    req.pause_enter_budget_ms = 100
    for key, value in lifecycle_request_fields(f.life).items(): setattr(req,key,value)
    req.expected_binding_revision = 4
    res.backend_instance_id, res.binding_revision, res.applied_binding_revision = 22, 5, 5
    res.result, res.applied_physics_iteration = res.RESULT_APPLIED, 10
    res.applied_sim_stamp = stamp(f.clock.ros)
    ack = BackendControlAck(serialize_message(req), serialize_message(res), f.clock.steady)
    f.ingress.begin_pose_mutation(ack)
    before = len(f.ingress.noisy_samples)
    moved = f.gt(); moved.pose.pose.position.x = 0.
    assert f.ingress.on_ground_truth(moved) is None
    assert len(f.ingress.noisy_samples) == before
    assert next(data for name,data in f.events if name == 'RESET_PAUSED_ORACLE')['message_cdr_hex'] == serialize_message(moved).hex()
    f.advance(); f.ingress.on_ground_truth(f.gt())
    assert f.ingress._pose_mutation is None
    changed = f.gt(); changed.pose.pose.position.x = 5.
    with pytest.raises(ValueError, match='same stamp changed bytes'):
        f.ingress.on_ground_truth(changed)


def test_oracle_conflict_preserves_both_original_payloads_before_rejection(source):
    from rclpy.serialization import deserialize_message
    f=source;original=f.gt();f.ingress.on_ground_truth(original)
    saved=f.ingress._last_gt_bytes
    modified=f.gt();modified.twist.twist.linear.z=-.1
    with pytest.raises(ValueError,match='oracle same stamp changed bytes'):
        f.ingress.on_ground_truth(modified)
    events=[data for event,data in f.events if event=='ORACLE_STAMP_CONFLICT']
    assert len(events)==1 and bytes.fromhex(events[0]['previous_cdr_hex'])==saved
    assert deserialize_message(bytes.fromhex(events[0]['previous_cdr_hex']),Odometry)==original
    assert deserialize_message(bytes.fromhex(events[0]['current_cdr_hex']),Odometry)==modified
    assert events[0]['source_stamp_ns']==f.clock.ros and f.ingress.fault is not None


def test_safety_provenance_ignores_only_cdr_padding_and_keeps_replay_age(source,monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    from rclpy.serialization import serialize_message as actual_serialize,deserialize_message
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module
    f=source;f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state=SafetyState();state.header.frame_id='base_link';state.header.stamp=stamp(f.clock.ros)
    count=[0];records=[]
    def serialization(msg):
        raw=actual_serialize(msg)
        if isinstance(msg,SafetyState):
            changed=bytearray(raw);count[0]+=1
            # Header kết thúc byte 26, state uint8 ở 26, padding trước uint32 ở 27.
            assert int.from_bytes(raw[12:16],'little')==10
            changed[27]=count[0]%256;raw=bytes(changed)
            assert deserialize_message(raw,SafetyState)==msg
            records.append(raw)
        return raw
    monkeypatch.setattr(module,'serialize_message',serialization)
    f.ingress.register_safety_publication(state,source_instance_id=44)
    f.ingress.on_safety_state(state)
    received=f.ingress.safety_received_ns
    f.advance();f.ingress.on_safety_state(state)
    assert records[0]!=records[1] and f.ingress.safety_received_ns==received
    changed=copy.deepcopy(state);changed.final_command.linear.y=.01
    with pytest.raises(ValueError,match='matching actual producer'):
        f.ingress.on_safety_state(changed)


def test_fresh_reset_scan_flows_through_runner_measurement_and_real_b1_commit(source):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    observed=[];workers=[]
    def measure(f):
        value=TrainingWorkerIO.__new__(TrainingWorkerIO)
        value.ingress=f.ingress
        value.now=lambda:f.clock.steady
        value.ros_now=lambda:f.clock.ros
        value.deadline_ns=f.clock.steady+1_000_000_000
        value.stop_requested=False;value.abort_requested=None;value.pump_error=None
        value._r06b_measurement_fault=None
        value.expected_paused=True;value.last_clock_ns=0;value.last_clock_advance_ns=f.clock.steady
        transform=NS(transform=NS(translation=NS(x=-0.031765,y=0.,z=.14),
                                   rotation=NS(x=0.,y=0.,z=0.,w=1.)))
        value.safety=NS(_tf_buffer=NS(lookup_transform=lambda *args:transform))
        value.asset={'sensor':{'extrinsic_xyz_m':[-0.031765,0.,.14]}}
        value.emit=lambda event,data:f.events.append((event,data))
        from rclpy.serialization import deserialize_message
        old = deserialize_message(next(iter(f.ingress.scans.values())).message_bytes,LaserScan)
        f.ingress.reset_noise(2026102900)
        pauses=[]
        async def inject_scan(seconds):
            if not pauses:
                f.ingress.on_scan(old)  # Callback trễ từ trước khi xóa buffer.
                pauses.append('old')
            elif pauses == ['old']:
                f.advance()
                fresh=copy.deepcopy(old);fresh.header.stamp=stamp(f.clock.ros)
                f.ingress.on_scan(fresh)
                f.ingress.on_receipt(f.receipt(2))
                f.ingress.on_ground_truth(f.gt())
                status=f.backend(iteration=2,sequence=2)
                status.applied_receipt_valid=True
                status.applied_final_publisher_instance_id=55
                status.applied_final_publish_sequence=2
                status.applied_physics_iteration=2
                status.applied_sim_stamp=stamp(f.clock.ros)
                f.ingress.on_backend(status)
                pauses.append('fresh')
            elif pauses == ['old', 'fresh']:
                # Window mới bắt đầu sau watermark của scan, cần physics kế tiếp.
                f.advance()
                fresh=copy.deepcopy(old);fresh.header.stamp=stamp(f.clock.ros)
                f.ingress.on_scan(fresh)
                f.ingress.on_ground_truth(f.gt())
                f.ingress.on_backend(f.backend(iteration=3,sequence=3))
                pauses.append('post-scan')
            else:
                f.advance()
                f.ingress.on_ground_truth(f.gt())
                iteration=f.ingress.physics_pairs[-1].iteration+1
                status=f.backend(iteration=iteration,sequence=iteration)
                status.applied_receipt_valid=True
                status.applied_final_publisher_instance_id=55
                status.applied_final_publish_sequence=3
                status.applied_physics_iteration=iteration
                status.applied_sim_stamp=stamp(f.clock.ros)
                f.ingress.on_backend(status)
                pauses.append('native-applied')
            f.clock.steady+=round(seconds*1e9)
            await asyncio.sleep(0)
        value.pause=inject_scan
        async def take():
            stream=value.measurements(deadline_ns=value.deadline_ns,after_iteration=0)
            item=await anext(stream)
            await stream.aclose()
            return item
        actual=asyncio.run(take())
        observed.append(actual)
        assert actual.stamp_ns==f.clock.ros and actual.footprint_clear
        assert pauses==['old','fresh','post-scan']
        workers.append(value)
    def commit(f,b1):
        from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlSession
        from mecanum_nav_rl.runtime_simulation.local_training_ports import LocalTrainingBackendControlPort
        calls=[]
        class Client:
            def call_async(self,request):
                calls.append(copy.deepcopy(request))
                response=Control.Response()
                response.schema_version=response.RESPONSE_SCHEMA_VERSION
                response.backend_instance_id=22
                response.request_sequence=request.request_sequence
                response.binding_revision=request.expected_binding_revision+1
                response.applied_binding_revision=response.binding_revision
                response.applied_physics_iteration=f.ingress.physics_pairs[-1].iteration
                response.applied_sim_stamp=stamp(f.clock.ros)
                response.result=response.RESULT_APPLIED
                response.reason_code=response.REASON_NONE
                return NS(done=lambda:True,result=lambda:response)
        value=workers[0]
        value.final=NS(publisher_instance_id=55)
        value.control=BackendControlSession(LocalTrainingBackendControlPort(Client()),f.ingress.identity,
            emit=lambda event,data:f.events.append((event,data)),now_ns=value.now,pause=value.pause)
        result,cutoff=asyncio.run(value.commit_and_confirm_observation0(b1,deadline_ns=value.deadline_ns))
        assert cutoff==observed[0].stamp_ns
        assert len(calls)==1 and calls[0].operation==Control.Request.OP_CONFIRM_OBSERVATION0
        return result
    chain=b1_runtime_chain(source,before_reset_commit=measure,stop_after_observation0=True,commit_runner=commit)
    assert len(observed)==1 and chain.observation0.shape==(81,)
    assert source.ingress.observation0_ack is not None
    assert source.ingress.observation0_ack.request.operation==Control.Request.OP_CONFIRM_OBSERVATION0


def test_b1_rejects_reset_receipt_pair_changed_after_runner_preview(source):
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending

    expected = []
    def changed_pair(f, b1):
        cutoff = f.clock.ros - 10_000_000
        selection = b1.preview_observation0_selection(cutoff)
        expected_pair = (selection.receipt.receipt_key, selection.adjacent_receipt.receipt_key)
        assert selection.receipt.final_publish_sequence == 1
        assert selection.adjacent_receipt.final_publish_sequence == 2
        with pytest.raises(B1SnapshotPending, match='selection changed before B1 commit'):
            b1.commit_observation0(cutoff, expected_selection_keys=(('stale',), ('stale',)))
        expected.append(expected_pair)
        return expected_pair

    result = b1_runtime_chain(source, commit_runner=changed_pair)
    assert result.observation0 == expected[0]


def _pause_transition_fixture(f):
    f.life.sequence += 1
    f.life.barrier_state, f.life.motion_permitted = f.life.BARRIER_NON_READY, False
    f.ingress.bind_lifecycle(f.life)
    first = f.gt()
    f.ingress.on_ground_truth(first)
    f.ingress.pause_admission_publication()
    f.ingress.begin_pause_transition(final_sequence=20, deadline_ns=f.clock.steady + 1_000_000_000)
    req, res = Control.Request(), Control.Response()
    req.schema_version, res.schema_version = req.SCHEMA_VERSION, res.RESPONSE_SCHEMA_VERSION
    req.operation, req.request_sequence, res.request_sequence = req.OP_PREPARE_RESET_PAUSE, 9, 9
    req.session_id, req.config_hash, req.asset_manifest_sha256 = 'b23-test', 'a'*64, 'b'*64
    req.coordinator_ingress_instance_id, req.expected_backend_instance_id = 11, 22
    req.final_publisher_instance_id, req.pause_fence_final_publish_sequence = 55, 20
    req.pause_enter_budget_ms = 100
    for key, value in lifecycle_request_fields(f.life).items(): setattr(req, key, value)
    req.expected_binding_revision = 4
    res.backend_instance_id, res.binding_revision, res.applied_binding_revision = 22, 5, 5
    res.result, res.applied_physics_iteration, res.applied_sim_stamp = res.RESULT_APPLIED, 10, stamp(f.clock.ros)
    return first, req, res


def test_pause_edge_zero_oracle_quarantined_until_matching_native_ack(source):
    f = source
    original, req, res = _pause_transition_fixture(f)
    # Physics tiến thêm một tick giữa lúc gửi intent và cạnh pause.
    f.advance(); original = f.gt(); f.ingress.on_ground_truth(original)
    res.applied_sim_stamp = stamp(f.clock.ros)
    prior_samples = tuple(f.ingress.noisy_samples.items())
    changed = copy.deepcopy(original)
    changed.twist.twist.linear.x = changed.twist.twist.linear.y = 0.
    assert f.ingress.on_ground_truth(changed) is None
    assert f.ingress.fault is None
    assert tuple(f.ingress.noisy_samples.items()) == prior_samples
    assert f.ingress._pause_transition['confirmed'] is False
    ack = BackendControlAck(serialize_message(req), serialize_message(res), f.clock.steady)
    f.ingress.confirm_pause_transition(ack)
    assert f.ingress._pause_transition['confirmed'] is True
    assert tuple(f.ingress.noisy_samples.items()) == prior_samples
    assert [name for name, _ in f.events].count('PAUSE_ORACLE_QUARANTINED') == 1
    assert [name for name, _ in f.events].count('PAUSE_ORACLE_CONFIRMED') == 1


def test_paused_zero_oracle_after_ack_deadline_is_quarantined_but_cannot_confirm(source):
    f = source
    original, req, res = _pause_transition_fixture(f)
    f.advance(1_100_000_000)
    state = f.backend(ns=f.clock.ros, iteration=10, sequence=2)
    state.paused = True
    state.local_zero_override = True
    state.fault_flags = 1
    f.ingress.on_backend(state)
    prior_samples = tuple(f.ingress.noisy_samples.items())
    changed = copy.deepcopy(original)
    changed.twist.twist.linear.x = 0.0
    changed.twist.twist.linear.y = 0.0
    changed.twist.twist.linear.z = 0.0
    changed.twist.twist.angular.x = 0.0
    changed.twist.twist.angular.y = 0.0
    changed.twist.twist.angular.z = 0.0

    assert f.ingress.on_ground_truth(changed) is None
    assert tuple(f.ingress.noisy_samples.items()) == prior_samples
    assert [name for name, _ in f.events].count('PAUSE_ORACLE_QUARANTINED') == 1
    late_ack = BackendControlAck(serialize_message(req), serialize_message(res), f.clock.steady)
    with pytest.raises(ValueError, match='pause transition ACK'):
        f.ingress.confirm_pause_transition(late_ack)
    assert f.ingress.fault is not None


@pytest.mark.parametrize('change', ['pose', 'nonzero_twist', 'different_ack_stamp', 'different_fence', 'late_ack'])
def test_pause_oracle_quarantine_fails_closed_on_conflicting_context(source, change):
    f = source
    original, req, res = _pause_transition_fixture(f)
    changed = copy.deepcopy(original)
    changed.twist.twist.linear.x = changed.twist.twist.linear.y = 0.
    if change == 'pose': changed.pose.pose.position.x += 1.
    if change == 'nonzero_twist': changed.twist.twist.linear.z = 0.01
    if change in ('pose', 'nonzero_twist'):
        with pytest.raises(ValueError, match='oracle same stamp changed bytes'):
            f.ingress.on_ground_truth(changed)
    else:
        assert f.ingress.on_ground_truth(changed) is None
        if change == 'different_ack_stamp': res.applied_sim_stamp = stamp(f.clock.ros - 10_000_000)
        if change == 'different_fence': req.pause_fence_final_publish_sequence += 1
        if change == 'late_ack': f.clock.steady += 1_000_000_000
        ack = BackendControlAck(serialize_message(req), serialize_message(res), f.clock.steady)
        with pytest.raises(ValueError, match='pause transition'):
            f.ingress.confirm_pause_transition(ack)
    assert f.ingress.fault is not None
    assert f.ingress.pending_ack is None


@pytest.mark.parametrize('path', ['r02e', 'r09b'])
def test_r02e_and_r09b_runner_helpers_do_not_invert_ingress_publication_locks(source, path):
    """Force the old ingress->producer / producer->ingress lock order with Events."""
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    from mecanum_nav_rl_interfaces.msg import SafetyState

    class RescueLock:
        """A test lock that lets teardown release a regression-created deadlock."""
        def __init__(self):
            self._lock = threading.Lock()

        def acquire(self, blocking=True, timeout=-1):
            return self._lock.acquire(blocking, timeout)

        def release(self):
            if self._lock.locked():
                self._lock.release()

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *_):
            self.release()

    f = source
    ingress = f.ingress
    if path == 'r02e':
        ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
        pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
        ingress.arm_pending(pending, publish_admission=False)
        ingress.last_published_sample_sequence = 41
        ingress.admission_publication_enabled = False
    else:
        ingress.inhibit()

    worker = object.__new__(TrainingWorkerIO)
    worker.ingress = ingress
    worker.now = ingress.now
    worker.emit = lambda event, facts: f.events.append((event, facts))
    if path == 'r02e':
        run_helper = lambda: worker.resume_r02e_admission_after_acceptance(
            acceptance={'postbind_sample_sequence':41,
                'postbind_native_accept_count':1,'pending_token_nonzero':True},
            fresh_sample_sequence=41, pending_token=bytes([7] * 16),
            step_index=1, transition_id='accepted-r02e')
    else:
        run_helper = worker.resume_r09b_fixture_inhibited_admission

    ingress.bind_safety_publisher_gid(bytes(range(1, 25)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    publication_lock = RescueLock()
    ingress._safety_publication_lock = publication_lock
    worker_holds_ingress = threading.Event()
    call_runner_helper = threading.Event()
    producer_holds_publication = threading.Event()
    helper_finished = threading.Event()
    producer_finished = threading.Event()
    errors = []

    def run_worker():
        try:
            with ingress.lock:
                worker_holds_ingress.set()
                if not call_runner_helper.wait(2.0):
                    raise AssertionError('runner helper was not released')
                run_helper()
            helper_finished.set()
        except BaseException as error:
            errors.append(error)

    def publish_then_observe_ingress(_message):
        producer_holds_publication.set()
        if not call_runner_helper.wait(2.0):
            raise AssertionError('worker did not reach its production helper')
        with ingress.lock:
            pass

    def run_producer():
        try:
            ingress.publish_safety_state(
                state, publish=publish_then_observe_ingress,
                source_instance_id=ingress.safe_stop_source_id)
            producer_finished.set()
        except BaseException as error:
            errors.append(error)

    worker_thread = threading.Thread(target=run_worker, name=f'{path}-runner-helper')
    producer_thread = threading.Thread(target=run_producer, name=f'{path}-safety-state-producer')
    worker_thread.start()
    assert worker_holds_ingress.wait(1.0)
    producer_thread.start()
    assert producer_holds_publication.wait(1.0)
    try:
        call_runner_helper.set()
        completed = helper_finished.wait(1.0) and producer_finished.wait(1.0)
    finally:
        call_runner_helper.set()
        publication_lock.release()
        worker_thread.join(1.0)
        producer_thread.join(1.0)

    assert completed, f'{path} helper/producer lock cycle did not complete: {errors!r}'
    assert not worker_thread.is_alive() and not producer_thread.is_alive()
    assert not errors
    if path == 'r02e':
        assert ingress.admission_publication_enabled
        assert ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    else:
        assert ingress.admission_publication_enabled
        assert ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED


def _start_blocked_admission_build(f, *, inhibit=True):
    entered, release = threading.Event(), threading.Event()
    original_emit = f.ingress.emit

    def controlled_emit(event, facts):
        original_emit(event, facts)
        if event == 'ADMISSION_BUILT' and not entered.is_set():
            entered.set()
            if not release.wait(2.0):
                raise AssertionError('controlled evidence sink was not released')

    f.ingress.emit = controlled_emit
    if inhibit:
        f.ingress.inhibit()
    errors = []

    def produce():
        try:
            f.ingress.on_ground_truth(f.gt())
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=produce, name='admission-built-writer-regression')
    thread.start()
    if not entered.wait(1.0):
        release.set()
        thread.join(1.0)
        raise AssertionError(
            f'producer did not emit ADMISSION_BUILT: errors={errors!r}; '
            f'events={[name for name, _ in f.events[-8:]]!r}')
    return thread, entered, release, errors


@pytest.mark.parametrize('had_pending', [False, True])
def test_admission_build_lock_only_reads_pending_when_present(source, had_pending):
    f = source
    ingress = f.ingress
    if had_pending:
        ingress.on_ground_truth(f.gt())
        ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
        ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP, 2))
        f.advance()
    else:
        ingress.inhibit()
    captured = []
    original_flush = ingress._flush_safety_publications
    ingress._flush_safety_publications = lambda publications, **_kwargs: captured.extend(publications)
    try:
        ingress.on_ground_truth(f.gt())
    finally:
        ingress._flush_safety_publications = original_flush
    assert len(captured) == 1 and captured[0][3] is had_pending
    f.events.clear()
    built = threading.Event()
    emit = ingress.emit
    def observe(event, facts):
        emit(event, facts)
        if event == 'ADMISSION_BUILT':
            built.set()
    ingress.emit = observe
    errors = []
    def flush():
        try:
            original_flush(captured)
        except BaseException as error:
            errors.append(error)
    ingress.lock.acquire()
    worker = threading.Thread(target=flush)
    worker.start()
    try:
        assert built.wait(0.2) is (not had_pending)
        assert worker.is_alive(), 'final revalidation must still wait for ingress lock'
    finally:
        ingress.lock.release()
        worker.join(2)
    assert not worker.is_alive() and not errors and built.is_set()
    event = next(facts for name, facts in f.events if name == 'ADMISSION_BUILT')
    assert (event['ack_observed_ns'] is not None) is had_pending


def test_backend_callback_fault_revokes_prepared_admission_before_publication(source):
    f = source
    producer, _, release, producer_errors = _start_blocked_admission_build(f)
    callback_done = threading.Event()
    callback_errors = []

    def backend_callback():
        invalid = f.backend(iteration=1, sequence=1)
        invalid.backend_instance_id += 1
        try:
            f.ingress.on_backend(invalid)
        except ValueError as error:
            callback_errors.append(str(error))
        finally:
            callback_done.set()

    callback = threading.Thread(target=backend_callback, name='backend-fault-callback')
    callback.start()
    try:
        assert callback_done.wait(1.0), 'fault callback waited for evidence writer'
        assert f.ingress.fault == 'backend source identity/schema mismatch'
        assert not f.sent
    finally:
        release.set()
        callback.join(1.0)
        producer.join(1.0)
    assert not callback.is_alive() and not producer.is_alive()
    assert not producer_errors
    assert callback_errors == ['backend source identity/schema mismatch']
    built = next(facts for event, facts in f.events if event == 'ADMISSION_BUILT')
    suppressed = next(facts for event, facts in f.events
        if event == 'ADMISSION_PUBLICATION_SUPPRESSED')
    assert suppressed['publication_attempt_id'] == built['publication_attempt_id']


def test_backend_callback_fault_suppresses_pending_policy_open_publication(source):
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    f.ingress.arm_pending(pending, publish_admission=False)
    f.ingress.resume_admission_publication()
    f.advance()
    producer, _, release, producer_errors = _start_blocked_admission_build(
        f, inhibit=False)
    callback_done = threading.Event()
    callback_errors = []

    def backend_callback():
        invalid = f.backend(iteration=2, sequence=2)
        invalid.backend_instance_id += 1
        try:
            f.ingress.on_backend(invalid)
        except ValueError as error:
            callback_errors.append(str(error))
        finally:
            callback_done.set()

    callback = threading.Thread(target=backend_callback,
        name='pending-policy-backend-fault-callback')
    callback.start()
    try:
        assert callback_done.wait(1.0), 'backend fault waited for POLICY_OPEN evidence sink'
        assert f.ingress.fault == 'backend source identity/schema mismatch'
        assert not f.sent, 'faulted POLICY_OPEN sample escaped after revocation'
    finally:
        release.set()
        callback.join(1.0)
        producer.join(1.0)
    assert not callback.is_alive() and not producer.is_alive()
    assert not producer_errors
    assert callback_errors == ['backend source identity/schema mismatch']
    built = next(facts for event, facts in f.events if event == 'ADMISSION_BUILT')
    suppressed = next(facts for event, facts in f.events
        if event == 'ADMISSION_PUBLICATION_SUPPRESSED')
    assert bytes.fromhex(built['message_cdr_hex'])
    assert suppressed['publication_attempt_id'] == built['publication_attempt_id']


def test_pending_step_replacement_suppresses_old_built_admission(source):
    f = source
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    old_pending = f.ack(Control.Request.OP_BIND_PENDING_STEP, 2)
    f.ingress.arm_pending(old_pending)
    f.advance(1)
    producer, _, release, errors = _start_blocked_admission_build(f, inhibit=False)
    replacement = f.ack(Control.Request.OP_BIND_PENDING_STEP, 3)
    replacement_request, replacement_response = replacement.request, replacement.response
    replacement_response.pending_admission_token = [8] * 16
    replacement = BackendControlAck(serialize_message(replacement_request),
        serialize_message(replacement_response), f.clock.steady)
    f.ingress.arm_pending(replacement)
    f.advance(1)
    try:
        release.set()
        producer.join(1.0)
    finally:
        release.set()
    assert not producer.is_alive() and not errors
    assert not f.sent
    assert any(event == 'ADMISSION_PUBLICATION_SUPPRESSED' for event, _ in f.events)

    f.ingress.emit = lambda event, facts: f.events.append((event, facts))
    f.ingress.on_ground_truth(f.gt())
    assert len(f.sent) == 1
    assert bytes(f.sent[0].admission_token) == bytes([8] * 16)


def test_slow_admission_evidence_cannot_publish_expired_sample_and_fresh_sample_continues(source):
    f = source
    producer, _, release, producer_errors = _start_blocked_admission_build(f)
    try:
        f.advance(f.ingress.profile['odometry_max_age_ms'] * 1_000_000 + 1)
    finally:
        release.set()
        producer.join(1.0)
    assert not producer.is_alive() and not producer_errors
    assert not f.sent
    stale = next(facts for event, facts in f.events
        if event == 'ADMISSION_SAMPLE_REJECTED')
    assert stale['reason'] == 'sample became stale while waiting for Safety publication'
    assert stale['source_ros_ns'] < stale['now_ros_ns']
    assert stale['steady_age_ns'] > stale['max_age_ns']

    f.ingress.emit = lambda event, facts: f.events.append((event, facts))
    f.advance(1)
    f.ingress.on_ground_truth(f.gt())
    assert len(f.sent) == 1
    assert f.sent[0].header.stamp == stamp(f.clock.ros)


@pytest.mark.parametrize('revoke', ['inhibit', 'reset', 'lifecycle'])
def test_admission_built_is_suppressed_after_revoke_reset_or_lifecycle_change(source, revoke):
    f = source
    producer, _, release, errors = _start_blocked_admission_build(f)
    revoke_done = threading.Event()

    def apply_revoke():
        if revoke == 'inhibit':
            f.ingress.inhibit()
        elif revoke == 'reset':
            f.ingress.reset_noise(2026120601)
        else:
            life = copy.deepcopy(f.life)
            life.sequence += 1
            life.episode_generation += 1
            life.barrier_stamp = stamp(f.clock.ros)
            f.ingress.bind_lifecycle(life)
        revoke_done.set()

    revoker = threading.Thread(target=apply_revoke, name=f'{revoke}-revoke')
    revoker.start()
    try:
        assert revoke_done.wait(1.0), f'{revoke} waited for ADMISSION_BUILT evidence'
        assert not f.sent
    finally:
        release.set()
        revoker.join(1.0)
        producer.join(1.0)
    assert not revoker.is_alive() and not producer.is_alive() and not errors
    assert not f.sent
    assert any(event == 'ADMISSION_PUBLICATION_SUPPRESSED' for event, _ in f.events)


def test_ingress_lock_probe_records_production_entrypoints_without_changing_output(source):
    import hashlib
    from rclpy.serialization import deserialize_message
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock
    f = source
    reference_events = []
    reference_sent = []
    reference = LocalTrainingIngress(f.ingress.identity, f.ingress.profile,
        final_publisher_id=55, policy_source_id=33, safe_stop_source_id=44,
        safety_publish=reference_sent.append,
        emit=lambda name, facts:reference_events.append((name, facts)),
        now_ns=lambda:f.clock.steady, now_ros_ns=lambda:f.clock.ros)
    reference.bind_lifecycle(f.life)
    reference.reset_noise(2026102900)
    reference.inhibit()
    reference_events.clear()
    probe = BoundedIngressLock()
    f.ingress.lock = probe
    probe.open_window()
    f.ingress.inhibit()
    f.events.clear()
    f.ingress.on_backend(f.backend())
    sample = f.ingress.on_ground_truth(f.gt())
    reference.on_backend(f.backend())
    reference_sample = reference.on_ground_truth(f.gt())
    probe.close_window()
    report = probe.report()
    rows = [row for slot in report['threads'] for row in slot['rows']]
    sites = [row[4] for row in rows]
    assert sample.output.snapshot.timestamp_ns == f.clock.ros
    assert len(f.ingress.physics_pairs) == 1 and f.sent
    assert sample == reference_sample
    assert f.sent == reference_sent
    def canonical_events(events, pair, sent):
        result = []
        for name, facts in events:
            if name == 'INGRESS_LOCK_TIMING':
                continue
            facts = dict(facts)
            if name == 'ADMISSION_BUILT':
                assert deserialize_message(bytes.fromhex(facts.pop('message_cdr_hex')),
                    LocalTrainingSafetyInput) == sent[0]
            if name == 'PHYSICS_PAIR':
                assert facts.pop('backend_sha256') == hashlib.sha256(pair.backend_bytes).hexdigest()
                assert facts.pop('oracle_sha256') == hashlib.sha256(pair.oracle_bytes).hexdigest()
            result.append((name, facts))
        return result
    actual_pair = f.ingress.physics_pairs[-1]
    reference_pair = reference.physics_pairs[-1]
    assert deserialize_message(actual_pair.backend_bytes, SimulationContactState) == deserialize_message(
        reference_pair.backend_bytes, SimulationContactState)
    assert deserialize_message(actual_pair.oracle_bytes, Odometry) == deserialize_message(
        reference_pair.oracle_bytes, Odometry)
    assert canonical_events(f.events, actual_pair, f.sent) == canonical_events(
        reference_events, reference_pair, reference_sent)
    assert any(site.get('function') == 'on_ground_truth' and
        site.get('source_stamp_ns') == f.clock.ros for site in sites)
    assert any(site.get('section') == 'backend_status' for site in sites)
    assert any(site.get('section') == 'admission_publication' and
        site.get('sample_sequence') == f.sent[-1].sample_sequence for site in sites)
    assert not report['unregistered_acquisitions'] and not report['metadata_errors_possible']


def test_ingress_lock_probe_preserves_nested_and_window_boundaries():
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock
    probe = BoundedIngressLock(rows_per_slot=4)
    with probe as value:
        assert value is True
        probe.open_window()
        with probe:
            pass  # Lấy trước window rồi reenter: không tạo outer hold giả.
    assert not probe.report()['threads']
    with probe:
        with probe:
            pass
        probe.close_window()  # Outer release sau stop phải được đánh dấu qua biên.
    report = probe.report()
    row = report['threads'][0]['rows'][0]
    assert row[5] == 1 and row[1] <= report['window']['end_ns'] <= row[6]
    assert report['nested_unobserved'] == 1
    assert report['boundary_crossing_or_unrecorded'] == 'UNKNOWN'


def test_ingress_lock_probe_preserves_nonblocking_timeout_exception_and_capacity():
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock
    probe = BoundedIngressLock(rows_per_slot=1)
    probe.open_window()
    held = threading.Event()
    release = threading.Event()
    def owner():
        with probe:
            held.set()
            assert release.wait(2.)
    thread = threading.Thread(target=owner)
    thread.start()
    try:
        assert held.wait(1.)
        assert probe.acquire(False) is False
        assert probe.acquire(timeout=.01) is False
    finally:
        release.set()
        thread.join(2.)
    assert not thread.is_alive()
    with pytest.raises(ValueError, match='original failure'):
        with probe:
            raise ValueError('original failure')
    with probe:
        pass
    probe.close_window()
    report = probe.report()
    assert report['failed_nonblocking_acquisition'] == 'UNKNOWN'
    assert sum(slot['dropped'] for slot in report['threads']) >= 1


def test_ingress_lock_probe_unregistered_slots_are_reported():
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock
    probe = BoundedIngressLock(slot_count=1)
    probe.open_window()
    def take():
        with probe:
            pass
    first = threading.Thread(target=take)
    second = threading.Thread(target=take)
    first.start(); first.join(1.)
    second.start(); second.join(1.)
    probe.close_window()
    report = probe.report()
    assert not first.is_alive() and not second.is_alive()
    assert len(report['threads']) == 1 and report['unregistered_acquisitions'] == 1


def test_ingress_lock_probe_release_on_observer_interrupt(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_lock_probe as module
    probe = module.BoundedIngressLock()
    probe.open_window()
    assert probe.acquire()
    with monkeypatch.context() as patch:
        def interrupt():
            raise KeyboardInterrupt('observer clock interrupted')
        patch.setattr(module.time, 'monotonic_ns', interrupt)
        with pytest.raises(KeyboardInterrupt, match='observer clock interrupted'):
            probe.release()
    acquired = []
    def try_acquire():
        acquired.append(probe.acquire(False))
        if acquired[-1]:
            probe.release()
    thread = threading.Thread(target=try_acquire)
    thread.start(); thread.join(1.)
    assert acquired == [True] and not thread.is_alive()
    assert probe.report()['metadata_errors_possible']


def test_ingress_lock_probe_does_not_read_clocks_outside_window(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_lock_probe as module
    probe = module.BoundedIngressLock()
    def unexpected():
        raise AssertionError('clock read outside capture')
    with monkeypatch.context() as patch:
        patch.setattr(module.time, 'monotonic_ns', unexpected)
        patch.setattr(module.time, 'thread_time_ns', unexpected)
        with probe:
            pass
    assert not probe.report()['metadata_errors_possible']
    probe.open_window()
    probe.close_window()
    with monkeypatch.context() as patch:
        patch.setattr(module.time, 'monotonic_ns', unexpected)
        patch.setattr(module.time, 'thread_time_ns', unexpected)
        with probe:
            pass
    assert not probe.report()['metadata_errors_possible']


def test_oracle_producer_spans_cover_retain_wake_and_admission(source):
    """Các leaf theo đúng callback; pair/admission vẫn giữ evidence canonical."""
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence
    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    owner = QueuedRunEvidence(Sink(), capacity=128)
    f = source
    f.ingress._producer_timing_owner = owner
    f.ingress.inhibit()
    wake = []
    f.ingress.physics_pair_ready_callback = lambda iteration, stamp: wake.append((iteration, stamp))
    previous = owner.begin_producer_timing()
    try:
        f.ingress.on_backend(f.backend())
        sample = f.ingress.on_ground_truth(f.gt())
        trace = owner.end_producer_timing(previous)
        previous = None
        spans = trace['records']
        names = [item['kind'] for item in spans]
        assert 'physics_retain' in names and 'physics_wake_enqueue' in names
        assert {'oracle_ingress_hold', 'physics_join_total', 'physics_status_deserialize',
                'physics_pair_evidence_build',
                'oracle_noise_accept', 'oracle_admission_prepare'} <= set(names)
        assert 'physics_oracle_deserialize' not in names
        hold = next(item for item in spans if item['kind'] == 'oracle_ingress_hold')
        status = next(item for item in spans if item['kind'] == 'physics_status_deserialize')
        join = next(item for item in spans if item['kind'] == 'physics_join_total'
                    and item['started_ns'] <= status['started_ns'] <= item['completed_ns'])
        assert hold['started_ns'] <= join['started_ns'] <= status['started_ns']
        assert status['completed_ns'] <= join['completed_ns'] <= hold['completed_ns']
        assert all(item.get('stamp_ns') == wake[0][1] for item in spans
                   if item['kind'] in ('oracle_ingress_hold', 'physics_status_deserialize',
                       'physics_oracle_deserialize', 'physics_pair_evidence_build', 'oracle_noise_accept'))
        assert 'admission_cdr' in names and 'admission_decision' in names
        assert next(item for item in spans if item['kind'] == 'admission_decision')['outcome'] == 'published'
        assert wake and sample and f.sent
        assert next(item for item in spans if item['kind'] == 'physics_retain')['stamp_ns'] == wake[0][1]
        assert trace['omitted'] == 0
    finally:
        if previous is not None:
            owner.end_producer_timing(previous)
        owner.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_oracle_join_leaf_probe_preserves_primary_deserialize_error(source, monkeypatch):
    """Probe vẫn ghi leaf lỗi và không thay exception gốc."""
    import time
    import rclpy.serialization
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence
    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    owner = QueuedRunEvidence(Sink(), capacity=128)
    source.ingress.on_backend(source.backend())
    source.ingress._producer_timing_owner = owner
    previous = owner.begin_producer_timing()
    def broken(*args, **kwargs):
        raise RuntimeError('fixture deserialize primary')
    monkeypatch.setattr(rclpy.serialization, 'deserialize_message', broken)
    try:
        with pytest.raises(RuntimeError, match='fixture deserialize primary'):
            source.ingress.on_ground_truth(source.gt())
        trace = owner.end_producer_timing(previous)
        previous = None
        names = [row['kind'] for row in trace['records']]
        assert 'physics_status_deserialize' in names and 'physics_join_total' in names
        assert 'oracle_ingress_hold' in names and 'physics_retain' not in names
    finally:
        if previous is not None:
            owner.end_producer_timing(previous)
        owner.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_oracle_join_leaf_probe_cap_does_not_change_pair(source):
    """Hết slot ghi omitted, pair production vẫn đủ identity."""
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence
    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    owner = QueuedRunEvidence(Sink(), capacity=128)
    source.ingress.on_backend(source.backend())
    source.ingress._producer_timing_owner = owner
    previous = owner.begin_producer_timing()
    try:
        for _ in range(32):
            owner.append_producer_timing({'kind':'fixture_full'})
        source.ingress.on_ground_truth(source.gt())
        trace = owner.end_producer_timing(previous)
        previous = None
        assert len(trace['records']) == 32 and trace['omitted'] > 0
        pair = source.ingress.physics_pairs[-1]
        assert pair.iteration == 1 and pair.stamp_ns == source.clock.ros
        assert [event for event, _ in source.events].count('PHYSICS_PAIR') == 1
    finally:
        if previous is not None:
            owner.end_producer_timing(previous)
        owner.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_oracle_producer_trace_exposes_stale_rejection_without_publication(source):
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence
    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    owner = QueuedRunEvidence(Sink(), capacity=128)
    f = source
    f.ingress.inhibit()
    f.ingress.on_backend(f.backend())
    f.ingress.emit = owner.record
    f.ingress._producer_timing_owner = owner
    previous = owner.begin_producer_timing()
    try:
        f.ingress.on_ground_truth(f.gt(), received_steady_ns=f.clock.steady-1_000_000_000)
        trace = owner.end_producer_timing(previous)
        previous = None
        names = [row.get('event') for row in trace['records']]
        assert 'ADMISSION_SAMPLE_REJECTED' in names
        assert 'ADMISSION_PUBLISHED' not in names
        assert not any(row.get('kind') == 'admission_decision' for row in trace['records'])
        assert trace['omitted'] == 0 and not f.sent
    finally:
        if previous is not None:
            owner.end_producer_timing(previous)
        owner.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


@pytest.mark.parametrize('lock_attribution', [False, True])
def test_oracle_ledger_events_progress_under_unrelated_emit_lock(source, lock_attribution):
    """Oracle giữ đúng thứ tự producer; PHYSICS_PAIR vẫn qua khóa chung."""
    import threading
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence, TrainingWorkerIO

    events = []
    published = threading.Event()
    class Sink:
        def record(self, event, facts, *, collected_ns=None):
            events.append((event, facts))
            if event == 'ADMISSION_PUBLISHED':
                published.set()
        def sync(self): pass
        def close(self): pass
    sink = QueuedRunEvidence(Sink(), capacity=128)
    worker = object.__new__(TrainingWorkerIO)
    worker._lock_attribution = lock_attribution
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker._emit_lock = threading.RLock()
    worker._oracle_lock_probe = threading.local()
    worker.events = []
    worker._accepted_policy_event_keys = set()
    f = source
    f.ingress.inhibit()
    f.ingress.on_backend(f.backend())
    f.ingress.emit = worker._emit
    failures = []
    def oracle():
        try:
            f.ingress.on_ground_truth(f.gt())
        except BaseException as error:
            failures.append(error)
    thread = threading.Thread(target=oracle, daemon=True)
    worker.oracle_executor_thread = thread
    worker._emit_lock.acquire()
    try:
        thread.start()
        assert published.wait(0.2), 'admission ledger bị chặn bởi khóa emit'
        assert f.sent and thread.is_alive()
    finally:
        worker._emit_lock.release()
        thread.join(2.0)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert not thread.is_alive() and not failures
    names = [name for name, _ in events]
    assert names.index('SAMPLE_RECEIVED') < names.index('ADMISSION_BUILT')
    assert names.index('ADMISSION_BUILT') < names.index('ADMISSION_PUBLISHED') < names.index('PHYSICS_PAIR')
    assert not worker.events


def test_oracle_wire_direct_route_is_scoped_and_fails_closed():
    import threading
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    worker = object.__new__(TrainingWorkerIO)
    worker._lock_attribution = True
    worker._event_sink_owner = None
    worker._emit_lock = threading.RLock()
    worker._oracle_lock_probe = threading.local()
    worker.events = []
    captured = []
    worker._event_sink = lambda name, facts: captured.append((name, facts))
    worker.oracle_executor_thread = threading.current_thread()
    oracle = {'topic':'/mecanum/internal/ground_truth/odom', 'wire_sha256':'a'*64}
    worker._emit('INGRESS_WIRE_RECEIVED', oracle)
    assert captured == [('INGRESS_WIRE_RECEIVED', oracle)]
    def fail(name, facts):
        raise RuntimeError('evidence queue failed')
    worker._event_sink = fail
    with pytest.raises(RuntimeError, match='evidence queue failed'):
        worker._emit('SAMPLE_RECEIVED', {'sample_sequence':1})
    worker._event_sink = lambda name, facts: captured.append((name, facts))
    acquired = threading.Event()
    release = threading.Event()
    def hold_lock():
        with worker._emit_lock:
            acquired.set()
            release.wait(1.0)
    holder = threading.Thread(target=hold_lock, daemon=True)
    holder.start()
    assert acquired.wait(1.0)
    complete = threading.Event()
    worker._lock_attribution = False
    def emit_disabled():
        worker._emit('INGRESS_WIRE_RECEIVED', oracle)
        complete.set()
    other = threading.Thread(target=emit_disabled, daemon=True)
    try:
        other.start()
        assert not complete.wait(0.05)
    finally:
        release.set()
        holder.join(1.0)
        other.join(1.0)
    assert complete.is_set()


@pytest.mark.parametrize('blocked_stage', ['serialize', 'history_copy'])
def test_safety_state_snapshot_does_not_hold_physics_ingress_lock(source, monkeypatch, blocked_stage):
    """Snapshot SafetyState chậm không nên giữ khóa physics shared."""
    from mecanum_nav_rl_interfaces.msg import SafetyState
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    f.ingress.register_safety_publication(state, source_instance_id=44)
    entered, release, oracle_done = threading.Event(), threading.Event(), threading.Event()
    errors = []
    original = module.serialize_message
    original_copy = module.copy.deepcopy
    state_copies = 0

    def blocked_serialize(value):
        if value is state and blocked_stage == 'serialize':
            entered.set()
            if not release.wait(2):
                raise TimeoutError('serializer release timed out')
        return original(value)

    def blocked_copy(value, *args, **kwargs):
        nonlocal state_copies
        if value is state:
            state_copies += 1
            if blocked_stage == 'history_copy' and state_copies == 2:
                entered.set()
                if not release.wait(2):
                    raise TimeoutError('history snapshot release timed out')
        return original_copy(value, *args, **kwargs)

    def safety_callback():
        try:
            f.ingress.on_safety_state(state)
        except BaseException as error:
            errors.append(error)

    def oracle_callback():
        try:
            f.ingress.on_ground_truth(f.gt())
            oracle_done.set()
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(module, 'serialize_message', blocked_serialize)
    monkeypatch.setattr(module.copy, 'deepcopy', blocked_copy)
    safety = threading.Thread(target=safety_callback, daemon=True)
    oracle = threading.Thread(target=oracle_callback, daemon=True)
    safety.start()
    try:
        assert entered.wait(1)
        oracle.start()
        assert oracle_done.wait(0.1), 'snapshot SafetyState giữ khóa physics'
    finally:
        release.set()
        safety.join(1)
        if oracle.ident is not None:
            oracle.join(1)
    assert not safety.is_alive() and not oracle.is_alive() and not errors
    assert f.ingress.safety_state == state
    assert f.ingress.safety_state is not state
    assert f.ingress.safety_states[-1][2] is not f.ingress.safety_state
    received = f.ingress.safety_received_ns
    history_count = len(f.ingress.safety_states)
    f.clock.steady += 10_000_000
    f.ingress.on_safety_state(state)
    assert f.ingress.safety_received_ns == received
    assert len(f.ingress.safety_states) == history_count
    state.header.frame_id = 'fixture mutation'
    assert f.ingress.safety_state.header.frame_id == 'base_link'
    assert f.ingress.safety_states[-1][2].header.frame_id == 'base_link'
    f.ingress.safety_state.header.frame_id = 'latest only'
    assert f.ingress.safety_states[-1][2].header.frame_id == 'base_link'


def test_oracle_serialization_does_not_hold_physics_ingress_lock(source, monkeypatch):
    """Serializer oracle bị giữ không được chặn backend vào khóa shared."""
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    oracle = f.gt()
    backend = f.backend(iteration=1, sequence=1)
    received = f.clock.steady
    serialized = []
    entered, release, backend_done = threading.Event(), threading.Event(), threading.Event()
    errors = []
    original = module.serialize_message
    def blocked_serialize(value):
        if value is oracle:
            entered.set()
            if not release.wait(2):
                raise TimeoutError('oracle serializer release timed out')
        raw = original(value)
        if value is oracle:
            serialized.append(raw)
        return raw
    def oracle_callback():
        try:
            f.ingress.on_ground_truth(oracle, received_steady_ns=received)
        except BaseException as error:
            errors.append(error)
    def backend_callback():
        try:
            f.ingress.on_backend(backend)
            backend_done.set()
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(module, 'serialize_message', blocked_serialize)
    oracle_thread = threading.Thread(target=oracle_callback, daemon=True)
    backend_thread = threading.Thread(target=backend_callback, daemon=True)
    oracle_thread.start()
    try:
        assert entered.wait(1)
        backend_thread.start()
        assert backend_done.wait(0.1), 'serializer oracle giữ khóa physics'
    finally:
        release.set()
        oracle_thread.join(1)
        if backend_thread.ident is not None:
            backend_thread.join(1)
    assert not oracle_thread.is_alive() and not backend_thread.is_alive() and not errors
    assert len(f.ingress.physics_pairs) == 1
    assert len(serialized) == 1
    assert f.ingress.physics_pairs[0].oracle_bytes == serialized[0]
    assert f.ingress.physics_pairs[0].oracle_received_steady_ns == received


def test_oracle_inhibit_during_serialization_revalidates_current_state(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.confirm_observation0(f.ack(Control.Request.OP_CONFIRM_OBSERVATION0))
    f.ingress.arm_pending(f.ack(Control.Request.OP_BIND_PENDING_STEP, 2))
    assert f.ingress.pending_ack is not None
    assert f.ingress.admission_state != LocalTrainingSafetyInput.ADMISSION_INHIBITED
    f.sent.clear()
    f.advance()
    oracle = f.gt()
    entered, release = threading.Event(), threading.Event()
    errors = []
    original = module.serialize_message
    def blocked_serialize(value):
        if value is oracle:
            entered.set()
            if not release.wait(2):
                raise TimeoutError('oracle serializer release timed out')
        return original(value)
    def produce():
        try:
            f.ingress.on_ground_truth(oracle)
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(module, 'serialize_message', blocked_serialize)
    thread = threading.Thread(target=produce, daemon=True)
    thread.start()
    try:
        assert entered.wait(1)
        f.ingress.inhibit()
    finally:
        release.set()
        thread.join(1)
    assert not thread.is_alive() and not errors
    assert f.sent and all(x.admission_state == x.ADMISSION_INHIBITED for x in f.sent)
    assert f.ingress.pending_ack is None


def test_oracle_invalid_received_fails_before_serializer(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    def unexpected_serialize(_value):
        raise AssertionError('invalid receive timestamp phải bị từ chối trước serialize')
    monkeypatch.setattr(module, 'serialize_message', unexpected_serialize)
    with pytest.raises(ValueError, match='oracle receive timestamp invalid'):
        source.ingress.on_ground_truth(source.gt(), received_steady_ns=-1)
    assert source.ingress.fault == 'oracle receive timestamp invalid'
    assert not source.sent


def test_oracle_serializer_failure_does_not_mutate_ingress(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    oracle = source.gt()
    def fail_serialize(value):
        if value is oracle:
            raise RuntimeError('oracle serialization failed')
        raise AssertionError('unexpected serialization')
    monkeypatch.setattr(module, 'serialize_message', fail_serialize)
    with pytest.raises(RuntimeError, match='oracle serialization failed'):
        source.ingress.on_ground_truth(oracle)
    assert not source.ingress.physics_pairs
    assert not source.ingress._oracles
    assert not source.sent


def test_backend_serialization_does_not_hold_oracle_ingress_lock(source, monkeypatch):
    """Chuẩn bị CDR chậm không được giữ khóa physics."""
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    backend = f.backend(iteration=1, sequence=1)
    oracle = f.gt()
    received = f.clock.steady
    entered, release, oracle_done = threading.Event(), threading.Event(), threading.Event()
    serialized = []
    errors = []
    serialize = module.serialize_message
    def intercepted_serialize(value):
        if value is backend:
            entered.set()
            if not release.wait(2):
                raise TimeoutError('backend serializer release timed out')
        raw = serialize(value)
        if value is backend:
            serialized.append(raw)
        return raw
    def backend_callback():
        try:
            f.ingress.on_backend(backend, received_steady_ns=received)
        except BaseException as error:
            errors.append(error)
    def oracle_callback():
        try:
            f.ingress.on_ground_truth(oracle)
            oracle_done.set()
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(module, 'serialize_message', intercepted_serialize)
    backend_thread = threading.Thread(target=backend_callback, daemon=True)
    oracle_thread = threading.Thread(target=oracle_callback, daemon=True)
    backend_thread.start()
    try:
        assert entered.wait(1)
        oracle_thread.start()
        assert oracle_done.wait(0.1), 'backend serializer giữ khóa physics'
    finally:
        release.set()
        backend_thread.join(1)
        if oracle_thread.ident is not None:
            oracle_thread.join(1)
    assert not backend_thread.is_alive() and not oracle_thread.is_alive() and not errors
    assert len(serialized) == 1 and len(f.ingress.physics_pairs) == 1
    assert f.ingress.physics_pairs[0].backend_bytes == serialized[0]
    assert f.ingress.physics_pairs[0].backend_received_steady_ns == received
    assert f.ingress.backend_state == backend and f.ingress.backend_state is not backend


def test_backend_duplicate_does_not_prepare_new_snapshot(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    message = f.backend(iteration=1, sequence=1)
    f.ingress.on_backend(message)
    original_state = f.ingress.backend_state
    same_bytes = f.ingress._last_status_bytes
    def fixed_serialize(value):
        assert value is message
        return same_bytes
    original_deepcopy = module.copy.deepcopy
    def reject_snapshot(value, *args, **kwargs):
        if value is message:
            raise AssertionError('DDS duplicate không được copy snapshot mới')
        return original_deepcopy(value, *args, **kwargs)
    monkeypatch.setattr(module, 'serialize_message', fixed_serialize)
    monkeypatch.setattr(module.copy, 'deepcopy', reject_snapshot)
    f.ingress.on_backend(message)
    assert f.ingress.backend_state is original_state
    assert f.ingress.fault is None


def test_backend_lifecycle_revalidated_after_serialization(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    backend = f.backend(iteration=1, sequence=1)
    entered, release = threading.Event(), threading.Event()
    errors = []
    original = module.serialize_message
    def blocked_serialize(value):
        if value is backend:
            entered.set()
            if not release.wait(2):
                raise TimeoutError('backend serializer release timed out')
        return original(value)
    def produce():
        try:
            f.ingress.on_backend(backend)
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(module, 'serialize_message', blocked_serialize)
    thread = threading.Thread(target=produce, daemon=True)
    thread.start()
    try:
        assert entered.wait(1)
        life = copy.deepcopy(f.life)
        life.sequence += 1
        life.episode_generation += 1
        life.barrier_stamp = stamp(f.clock.ros)
        f.ingress.bind_lifecycle(life)
    finally:
        release.set()
        thread.join(1)
    assert not thread.is_alive() and not errors
    assert any(event == 'BACKEND_OLD_CONTEXT' for event, _ in f.events)
    assert not f.ingress.physics_pairs


def test_receipt_serialization_does_not_hold_oracle_ingress_lock(source, monkeypatch):
    """Serializer receipt chậm không được chặn oracle trên khóa chung."""
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    receipt = f.receipt(1)
    oracle = f.gt()
    received = f.clock.steady
    entered, release, oracle_done = threading.Event(), threading.Event(), threading.Event()
    serialized, errors = [], []
    original = module.serialize_message
    def blocked_serialize(value):
        if value is receipt:
            entered.set()
            if not release.wait(2):
                raise TimeoutError('receipt serializer release timed out')
        raw = original(value)
        if value is receipt:
            serialized.append(raw)
        return raw
    def produce_receipt():
        try:
            f.ingress.on_receipt(receipt, received_ns=received)
        except BaseException as error:
            errors.append(error)
    def produce_oracle():
        try:
            f.ingress.on_ground_truth(oracle)
            oracle_done.set()
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(module, 'serialize_message', blocked_serialize)
    receipt_thread = threading.Thread(target=produce_receipt, daemon=True)
    oracle_thread = threading.Thread(target=produce_oracle, daemon=True)
    receipt_thread.start()
    try:
        assert entered.wait(1)
        oracle_thread.start()
        assert oracle_done.wait(0.1), 'receipt serializer giữ khóa physics'
    finally:
        release.set()
        receipt_thread.join(1)
        if oracle_thread.ident is not None:
            oracle_thread.join(1)
    assert not receipt_thread.is_alive() and not oracle_thread.is_alive() and not errors
    assert len(serialized) == 1
    assert f.ingress._receipt_bytes[receipt.final_publish_sequence] == serialized[0]
    assert f.ingress.receipts[-1].received_steady_ns == received


def test_receipt_serializer_failure_does_not_mutate_ingress(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    receipt = source.receipt(1)
    def fail_serialize(value):
        if value is receipt:
            raise RuntimeError('receipt serialization failed')
        raise AssertionError('unexpected serialization')
    monkeypatch.setattr(module, 'serialize_message', fail_serialize)
    with pytest.raises(RuntimeError, match='receipt serialization failed'):
        source.ingress.on_receipt(receipt)
    assert not source.ingress.receipts and not source.ingress._receipt_bytes
    assert source.ingress._last_receipt_sequence == 0


def test_receipt_lifecycle_revalidated_after_serialization(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as module

    f = source
    receipt = f.receipt(1)
    entered, release = threading.Event(), threading.Event()
    errors = []
    original = module.serialize_message
    def blocked_serialize(value):
        if value is receipt:
            entered.set()
            if not release.wait(2):
                raise TimeoutError('receipt serializer release timed out')
        return original(value)
    def produce():
        try:
            f.ingress.on_receipt(receipt)
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(module, 'serialize_message', blocked_serialize)
    thread = threading.Thread(target=produce, daemon=True)
    thread.start()
    try:
        assert entered.wait(1)
        life = copy.deepcopy(f.life)
        life.sequence += 1
        life.episode_generation += 1
        life.barrier_stamp = stamp(f.clock.ros)
        f.ingress.bind_lifecycle(life)
    finally:
        release.set()
        thread.join(1)
    assert not thread.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], ValueError)
    assert 'receipt publication source/order/context mismatch' in str(errors[0])
    assert not f.ingress.receipts and not f.ingress._receipt_bytes


def _reset_scan_fixture(f):
    scan = LaserScan()
    scan.header.frame_id, scan.header.stamp = 'lidar_frame', stamp(f.clock.ros)
    scan.range_min, scan.range_max = .1, 8.
    scan.angle_min, scan.angle_max = -math.pi, math.pi
    scan.angle_increment = 2 * math.pi / 499
    scan.ranges = [float('inf')] * 500
    return scan


def test_reset_scan_view_reads_without_unrelated_physics_lock_and_keeps_replay(source):
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    f.advance()
    scan = _reset_scan_fixture(f)
    f.ingress.on_scan(scan)
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    result, finished = [], threading.Event()
    def read():
        result.append(io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady))
        finished.set()
    thread = threading.Thread(target=read)
    try:
        with f.ingress.lock:
            thread.start()
            progressed = finished.wait(.2)
    finally:
        thread.join(2.)
    assert progressed and result == [f.ingress.scans[f.clock.ros]]
    view = f.ingress.reset_scan_view_snapshot()
    first_received = result[0].received_steady_ns
    f.advance()
    f.ingress.on_scan(scan)
    assert f.ingress.reset_scan_view_snapshot() is view
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros,
        now_steady_ns=f.clock.steady).received_steady_ns == first_received
    copied = f.ingress.snapshot_for_b1_commit()
    f.ingress.on_scan(_reset_scan_fixture(f))
    copy_io = object.__new__(TrainingWorkerIO)
    copy_io.ingress = copied
    assert copy_io.fresh_reset_scan(now_ros_ns=f.clock.ros,
        now_steady_ns=f.clock.steady).stamp_ns == scan.header.stamp.sec*1_000_000_000+scan.header.stamp.nanosec


def test_reset_scan_view_evict_barrier_reset_and_partial_failure(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    f.ingress.CAPACITY = 2
    scans = []
    for _ in range(3):
        f.advance()
        scan = _reset_scan_fixture(f)
        scans.append(scan)
        f.ingress.on_scan(scan)
    view = f.ingress.reset_scan_view_snapshot()
    assert len(view.entries) == 2 and view.entries[0][0] == f.clock.ros-10_000_000
    f.life.sequence += 1
    f.life.barrier_stamp = stamp(f.clock.ros)
    f.ingress.bind_lifecycle(f.life)
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady) is None
    held = f.ingress.reset_scan_view_snapshot()
    f.life.sequence += 1
    f.ingress.bind_lifecycle(f.life)
    assert f.ingress.reset_scan_view_snapshot() is held
    f.ingress.reset_noise(1)
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady) is None
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    original_put = f.ingress._put
    def partial_failure(mapping, key, value, name, *args, **kwargs):
        mapping.clear()
        raise RuntimeError('partial scan mutation')
    monkeypatch.setattr(f.ingress, '_put', partial_failure)
    f.advance()
    with pytest.raises(RuntimeError, match='partial scan mutation'):
        f.ingress.on_scan(_reset_scan_fixture(f))
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady) is None
    monkeypatch.setattr(f.ingress, '_put', original_put)
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady) is None
    f.ingress.reset_noise(2)
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady) is not None
    f.life.sequence += 1
    f.life.episode_generation += 1
    f.ingress.bind_lifecycle(f.life)
    assert f.ingress.reset_scan_view_snapshot().entries == ()
    assert io.fresh_reset_scan(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady) is None


def test_reset_scan_view_transition_waits_for_complete_publication(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    f.advance()
    new_scan = _reset_scan_fixture(f)
    original_put = f.ingress._put
    entered, release, done = threading.Event(), threading.Event(), threading.Event()
    result, errors = [], []
    probe = {'marks': {}, 'metadata_errors': 0}
    def blocked_put(*args, **kwargs):
        entered.set()
        if not release.wait(2):
            raise RuntimeError('test timed out')
        return original_put(*args, **kwargs)
    monkeypatch.setattr(f.ingress, '_put', blocked_put)
    def write():
        try:
            f.ingress.on_scan(new_scan)
        except Exception as exc:
            errors.append(exc)
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    def read():
        try:
            result.append(io.fresh_reset_scan(now_ros_ns=f.clock.ros,
                now_steady_ns=f.clock.steady, _scan_probe=probe))
        finally:
            done.set()
    writer = threading.Thread(target=write)
    reader = threading.Thread(target=read)
    try:
        writer.start()
        assert entered.wait(1)
        reader.start()
        assert not done.wait(.05)
    finally:
        release.set()
        writer.join(2)
        if reader.ident is not None:
            reader.join(2)
    assert not writer.is_alive() and not reader.is_alive() and not errors
    assert result[0].stamp_ns == f.clock.ros
    assert all('view_transition_lock_' + stage in probe['marks']
        for stage in ('started', 'acquired', 'released'))


def test_reset_scan_view_changed_fallback_is_bounded(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    calls = []
    def changed(view):
        calls.append(view)
        return False
    monkeypatch.setattr(f.ingress, 'is_reset_scan_view_current', changed)
    probe = {'marks': {}, 'metadata_errors': 0}
    result = io.fresh_reset_scan(now_ros_ns=f.clock.ros,
        now_steady_ns=f.clock.steady, _scan_probe=probe)
    assert result.stamp_ns == f.clock.ros and len(calls) == 1
    assert all('view_changed_lock_' + stage in probe['marks']
        for stage in ('started', 'acquired', 'released'))


@pytest.mark.parametrize('backend_first', [False, True])
def test_wake_probe_records_actual_physics_pair_retain_before_notify(source, backend_first):
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedPhysicsWakeProbe
    f = source
    probe = BoundedPhysicsWakeProbe()
    probe.open()
    f.ingress._physics_wake_probe = probe
    f.ingress.physics_pair_ready_callback = lambda iteration, stamp_ns: probe.record('notify', iteration, stamp_ns)
    backend = f.backend(iteration=1, sequence=1)
    if backend_first:
        f.ingress.on_backend(backend)
        f.ingress.on_ground_truth(f.gt())
    else:
        f.ingress.on_ground_truth(f.gt())
        f.ingress.on_backend(backend)
    rows = list(probe.channels['MainThread']['rows'])
    assert [row['stage'] for row in rows] == ['retained', 'notify']
    assert rows[0]['iteration'] == rows[1]['iteration'] == 1
    assert rows[0]['stamp_ns'] == rows[1]['stamp_ns'] == f.clock.ros
    assert rows[0]['mono_ns'] <= rows[1]['mono_ns']


@pytest.mark.parametrize('target', ['ORACLE_INGRESS_LOCK_WAIT', 'RESET_ORACLE_POST_LOCK_TIMING'])
def test_oracle_post_lock_diagnostics_do_not_wait_for_shared_emitter(source, tmp_path, target):
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO, QueuedRunEvidence, RunEvidence
    f = source
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    io._accepted_policy_event_keys = set()
    def emit(name, facts):
        if name in ('ORACLE_INGRESS_LOCK_WAIT', 'RESET_ORACLE_POST_LOCK_TIMING') and name != target:
            return sink.record(name, facts)
        return io._emit(name, facts)
    f.ingress.emit = emit
    f.ingress._reset_pair_trace_state = {'remaining':0, 'remaining_oracle_locks':1}
    finished = threading.Event()
    failures = []
    def receive():
        try:
            f.ingress.on_ground_truth(f.gt())
        except BaseException as error:
            failures.append(error)
        finally:
            finished.set()
    thread = threading.Thread(target=receive, name='b23-oracle-ingress')
    io.oracle_executor_thread = thread
    try:
        with io._emit_lock:
            thread.start()
            progressed = finished.wait(.2)
    finally:
        thread.join(2)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert progressed and not thread.is_alive() and not failures
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').read_text().splitlines()]
    names = [row['event'] for row in rows]
    assert names.index('ORACLE_INGRESS_LOCK_WAIT') < names.index('RESET_ORACLE_POST_LOCK_TIMING')
    for row in rows:
        if row['event'] in ('ORACLE_INGRESS_LOCK_WAIT', 'RESET_ORACLE_POST_LOCK_TIMING'):
            assert row['facts']['source_stamp_ns'] == f.clock.ros


def test_oracle_lock_wait_default_trace_emits_without_shared_emitter(source, tmp_path, monkeypatch):
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO, QueuedRunEvidence, RunEvidence
    f = source
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    io._accepted_policy_event_keys = set()
    f.ingress.emit = io._emit
    f.ingress._reset_pair_trace_state = {'remaining':0, 'remaining_oracle_locks':0}
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    failures = []
    original = f.ingress.noise_port.accept_ground_truth
    def hold_real_ingress(sample):
        entered.set()
        if not release.wait(2):
            raise TimeoutError('test ingress gate timed out')
        return original(sample)
    monkeypatch.setattr(f.ingress.noise_port, 'accept_ground_truth', hold_real_ingress)
    def receive():
        try:
            f.ingress.on_ground_truth(f.gt())
        except BaseException as error:
            failures.append(error)
        finally:
            finished.set()
    thread = threading.Thread(target=receive, name='b23-oracle-ingress')
    io.oracle_executor_thread = thread
    try:
        thread.start()
        assert entered.wait(1)
        with io._emit_lock:
            assert not finished.wait(.02)
            release.set()
            progressed = finished.wait(.2)
    finally:
        release.set()
        thread.join(2)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert progressed and not thread.is_alive() and not failures
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').read_text().splitlines()]
    records = [row['facts'] for row in rows if row['event']=='ORACLE_INGRESS_LOCK_WAIT']
    assert len(records) == 1 and records[0]['lock_hold_ns'] >= 5_000_000
    assert records[0]['source_stamp_ns'] == f.clock.ros



@pytest.mark.parametrize('last_arrival', ['backend', 'receipt'])
@pytest.mark.parametrize('fail_notification', [False, True])
@pytest.mark.parametrize('probe_enabled', [False, True])
def test_application_notify_probe_preserves_production_result(source, last_arrival, fail_notification, probe_enabled):
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock

    f = source
    if probe_enabled:
        f.ingress.lock = BoundedIngressLock()
        f.ingress.lock.open_window()
    receipt = f.receipt(1)
    status = f.backend(iteration=1, sequence=1)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 1
    status.applied_physics_iteration = 1
    status.applied_sim_stamp = stamp(f.clock.ros)
    if last_arrival == 'backend':
        f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
        invoke = lambda: f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
    else:
        f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
        invoke = lambda: f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    seen = []
    def notify(key, received):
        seen.append((key, received))
        if fail_notification:
            raise ValueError('original notification error')
    f.ingress.application_ready_callback = notify
    if fail_notification:
        with pytest.raises(ValueError, match='original notification error'):
            invoke()
    else:
        invoke()
    assert seen == [(1, f.clock.steady)]
    if probe_enabled:
        f.ingress.lock.close_window()
        report = f.ingress.lock.report()
        rows = [row for slot in report['threads'] for row in slot['application_notify_rows']]
        assert len(rows) == 1
        row = rows[0]
        assert (row['publisher_id'], row['sequence'], row['received_ns'], row['success']) == (
            55, 1, f.clock.steady, not fail_notification)
        assert not row['boundary'] and row['started_ns'] <= row['completed_ns']
        assert row['thread_cpu_started_ns'] <= row['thread_cpu_completed_ns']
    assert 1 in f.ingress._application_bytes and 1 in f.ingress._receipt_views
    if fail_notification:
        assert not any(name == 'NATIVE_APPLICATION_JOINED' for name, _ in f.events)
        if last_arrival == 'backend':
            assert f.clock.ros not in f.ingress._states
        else:
            assert 1 not in f.ingress._unresolved_applications
            assert not any(name == 'RECEIPT_RECEIVED' for name, _ in f.events)
    else:
        assert sum(name == 'NATIVE_APPLICATION_JOINED' for name, _ in f.events) == 1


def test_application_notify_probe_marks_capacity_and_boundary():
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock
    lock = BoundedIngressLock(slot_count=1, rows_per_slot=1)
    lock.open_window()
    with lock:
        first = lock.begin_application_notify()
        lock.close_window()
        lock.end_application_notify(first, publisher_id=55, sequence=1, received_ns=2, success=True)
        lock.end_application_notify(first, publisher_id=55, sequence=2, received_ns=3, success=False)
    slot = lock.report()['threads'][0]
    assert slot['application_notify_rows'][0]['boundary'] is True
    assert slot['application_notify_dropped'] == 1


@pytest.mark.parametrize('last_arrival', ['backend', 'receipt'])
def test_application_join_without_waiter_needs_no_loop_enqueue(source, last_arrival):
    """Hai caller production vẫn commit exact application không có waiter."""
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    receipt = f.receipt(1)
    status = f.backend(iteration=1, sequence=1)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 1
    status.applied_physics_iteration = 1
    status.applied_sim_stamp = stamp(f.clock.ros)
    worker = object.__new__(TrainingWorkerIO)
    enqueued = []
    worker._backend_application_loop = NS(is_closed=lambda: False,
        call_soon_threadsafe=lambda callback: enqueued.append(callback))
    worker._backend_application_event = NS(set=lambda: None)
    f.ingress.application_ready_callback = worker._notify_backend_application_waiter
    if last_arrival == 'backend':
        f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
        f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
    else:
        f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
        f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    assert enqueued == []
    assert f.ingress.application_for_receipt(receipt) is not None
    assert sum(name == 'NATIVE_APPLICATION_JOINED' for name, _ in f.events) == 1


def test_application_no_waiter_lifecycle_change_invalidates_old_proof(source):
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    receipt = f.receipt(1)
    status = f.backend(iteration=1, sequence=1)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 1
    status.applied_physics_iteration = 1
    status.applied_sim_stamp = stamp(f.clock.ros)
    worker = object.__new__(TrainingWorkerIO)
    enqueued = []
    worker._backend_application_loop = NS(is_closed=lambda: False,
        call_soon_threadsafe=lambda callback: enqueued.append(callback))
    worker._backend_application_event = NS(set=lambda: None)
    f.ingress.application_ready_callback = worker._notify_backend_application_waiter
    f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
    assert f.ingress.application_for_receipt(receipt) is not None
    life = copy.deepcopy(f.life)
    life.sequence += 1
    life.episode_generation += 1
    life.barrier_stamp = stamp(f.clock.ros)
    f.ingress.bind_lifecycle(life)
    assert f.ingress.application_for_receipt(receipt) is None
    assert enqueued == []


@pytest.mark.parametrize('oracle_first', [True, False])
def test_physics_join_reuses_owned_oracle_without_deserializing_cdr(source, monkeypatch, oracle_first):
    import hashlib
    import rclpy.serialization as serialization
    original = serialization.deserialize_message
    calls = []
    def guarded(raw, message_type):
        calls.append(message_type)
        assert message_type is not Odometry, 'oracle CDR decoded inside join lock'
        return original(raw, message_type)
    monkeypatch.setattr(serialization, 'deserialize_message', guarded)
    f = source
    gt = f.gt()
    raw = serialize_message(gt)
    backend = f.backend(iteration=1, sequence=1)
    if oracle_first:
        f.ingress.on_ground_truth(gt)
        gt.header.frame_id = 'mutated'
        gt.twist.twist.linear.x = 3.0
        f.ingress.on_backend(backend)
    else:
        f.ingress.on_backend(backend)
        f.ingress.on_ground_truth(gt)
        gt.header.frame_id = 'mutated'
        gt.twist.twist.linear.x = 3.0
    pair = f.ingress.physics_pairs[-1]
    fact = next(data for name, data in f.events if name == 'PHYSICS_PAIR')
    assert pair.oracle_bytes == raw
    assert fact['oracle_sha256'] == hashlib.sha256(raw).hexdigest()
    assert fact['oracle_frame_id'] == 'world'
    assert fact['oracle_child_frame_id'] == 'base_link'
    assert fact['oracle_stamp_ns'] == f.clock.ros
    assert fact['body_twist'] == [0.02, -0.03, 0.0]
    assert calls == [SimulationContactState]


def test_slow_oracle_join_deserializer_does_not_hold_ingress_lock(source, monkeypatch):
    import rclpy.serialization as serialization
    f = source
    oracle = f.gt()
    f.ingress.on_ground_truth(oracle)
    original = serialization.deserialize_message
    entered, release, done = threading.Event(), threading.Event(), threading.Event()
    errors = []
    def slow(raw, message_type):
        if message_type is Odometry:
            entered.set()
            assert release.wait(2)
        return original(raw, message_type)
    monkeypatch.setattr(serialization, 'deserialize_message', slow)
    def join():
        try:
            f.ingress.on_backend(f.backend(iteration=1, sequence=1))
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()
    thread = threading.Thread(target=join)
    thread.start()
    try:
        completed_before_release = done.wait(.2)
        got_lock = f.ingress.lock.acquire(blocking=False)
        if got_lock:
            f.ingress.lock.release()
    finally:
        release.set(); thread.join(2)
    assert not thread.is_alive() and not errors
    assert completed_before_release and got_lock, 'oracle deserialize blocked join and ingress lock'
    assert not entered.is_set()
    assert f.ingress.physics_pairs[-1].oracle_bytes == serialize_message(oracle)


def test_reset_cached_pair_retention_invalidated_before_eviction_and_reset(source):
    from collections import deque
    f = source
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend())
    first = f.ingress.physics_pairs[0]
    with f.ingress.lock:
        f.ingress.physics_pairs = deque(f.ingress.physics_pairs, maxlen=2)
        token = f.ingress._physics_retention_token
        f.ingress._retain_physics_pair(replace(first, iteration=2, stamp_ns=first.stamp_ns + 1))
        assert f.ingress.is_physics_retention_token_current(token)
        f.ingress._retain_physics_pair(replace(first, iteration=3, stamp_ns=first.stamp_ns + 2))
        assert not f.ingress.is_physics_retention_token_current(token)
    token = f.ingress._physics_retention_token
    view = f.ingress.reset_scan_view_snapshot()
    f.ingress.reset_noise(2026102901)
    assert not f.ingress.is_physics_retention_token_current(token)
    assert not f.ingress.is_reset_scan_view_current(view)


def test_measurements_reuses_committed_next_pair_while_ingress_lock_held(source):
    import asyncio
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    f = source
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    io._r01a_smoke = True
    io._r06b_measurement_fault = {}
    io.fault_hooks = set()
    io.now = time.monotonic_ns
    io.ros_now = lambda: f.clock.ros
    io.deadline_ns = io.now() + 2_000_000_000
    io.check = lambda **kwargs: None
    io.pause = asyncio.sleep
    io.fresh_reset_scan = lambda **kwargs: NS(stamp_ns=f.clock.ros, received_steady_ns=f.clock.steady)
    io._reset_scan_clearance = lambda _pair, *, geometry_cache=None: 1.0
    events = []
    io.emit = lambda event, facts: events.append((event, facts))
    held, release = threading.Event(), threading.Event()

    def create_pairs():
        for iteration in (1, 2):
            f.advance()
            f.ingress.on_ground_truth(f.gt())
            f.ingress.on_backend(f.backend(iteration=iteration, sequence=iteration))

    def hold_lock():
        with f.ingress.lock:
            held.set()
            assert release.wait(1)

    async def run():
        io._physics_pair_event = asyncio.Event()
        asyncio.get_running_loop().call_soon(create_pairs)
        stream = io.measurements(deadline_ns=io.deadline_ns, after_iteration=0)
        first = await anext(stream)
        thread = threading.Thread(target=hold_lock)
        thread.start()
        assert held.wait(1)
        try:
            second = await asyncio.wait_for(anext(stream), timeout=.1)
            assert not release.is_set()
        finally:
            release.set()
            thread.join(1)
            await stream.aclose()
        assert not thread.is_alive()
        assert (first.iteration, second.iteration) == (1, 2)
        assert first.session_id == second.session_id == 'b23-test'
        recorded = [facts for event, facts in events if event == 'RESET_MEASUREMENT']
        assert [facts['iteration'] for facts in recorded] == [1, 2]
        assert [facts['reused_snapshot_pair'] for facts in recorded] == [False, True]

    asyncio.run(run())


def test_measurements_finds_later_committed_pair_while_ingress_lock_held(source):
    import asyncio
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    io._r01a_smoke = True
    io._r06b_measurement_fault = {}
    io.fault_hooks = set()
    io.now = time.monotonic_ns
    io.ros_now = lambda: f.clock.ros
    io.deadline_ns = io.now() + 2_000_000_000
    io.check = lambda **kwargs: None
    io.pause = asyncio.sleep
    io.fresh_reset_scan = lambda **kwargs: NS(stamp_ns=f.clock.ros, received_steady_ns=f.clock.steady)
    io._reset_scan_clearance = lambda _pair, *, geometry_cache=None: 1.0
    events = []
    io.emit = lambda event, facts: events.append((event, facts))
    held, release = threading.Event(), threading.Event()

    def produce(iteration):
        f.advance()
        f.ingress.on_ground_truth(f.gt())
        f.ingress.on_backend(f.backend(iteration=iteration, sequence=iteration))

    def hold_lock():
        with f.ingress.lock:
            held.set()
            assert release.wait(1)

    async def run():
        io._physics_pair_event = asyncio.Event()
        asyncio.get_running_loop().call_soon(produce, 1)
        stream = io.measurements(deadline_ns=io.deadline_ns, after_iteration=0)
        first = await anext(stream)
        produce(2)
        thread = threading.Thread(target=hold_lock)
        thread.start()
        assert held.wait(1)
        try:
            second = await asyncio.wait_for(anext(stream), timeout=.1)
            assert not release.is_set()
        finally:
            release.set()
            thread.join(1)
            await stream.aclose()
        assert not thread.is_alive()
        assert (first.iteration, second.iteration) == (1, 2)
        assert first.session_id == second.session_id == 'b23-test'
        recorded = [facts for event, facts in events if event == 'RESET_MEASUREMENT']
        assert [facts['iteration'] for facts in recorded] == [1, 2]
        assert recorded[-1]['reused_published_pair'] is True
        assert recorded[-1]['snapshot_busy_polls'] == 1
    asyncio.run(run())


@pytest.mark.parametrize('oracle_first', [True, False])
def test_r01a_published_pair_window_both_arrival_orders(source, oracle_first):
    import hashlib
    from rclpy.serialization import deserialize_message
    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    oracle, backend = f.gt(), f.backend()
    if oracle_first:
        f.ingress.on_ground_truth(oracle)
        f.ingress.on_backend(backend)
    else:
        f.ingress.on_backend(backend)
        f.ingress.on_ground_truth(oracle)
    token, pairs = f.ingress._r01a_reset_pair_window
    assert token is f.ingress._physics_retention_token
    assert len(pairs) == 1 and pairs[0] is f.ingress.physics_pairs[-1]
    assert deserialize_message(pairs[0].oracle_bytes, type(oracle)) == oracle
    assert deserialize_message(pairs[0].backend_bytes, type(backend)) == backend
    facts = [facts for event, facts in f.events if event == 'PHYSICS_PAIR'][-1]
    assert hashlib.sha256(pairs[0].oracle_bytes).hexdigest() == facts['oracle_sha256']
    assert hashlib.sha256(pairs[0].backend_bytes).hexdigest() == facts['backend_sha256']


def test_r01a_published_pair_window_is_bounded_and_not_retagged(source):
    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend())
    first = f.ingress.physics_pairs[-1]
    old_token = f.ingress._physics_retention_token
    with f.ingress.lock:
        for iteration in range(2, 19):
            current = replace(first, iteration=iteration, stamp_ns=first.stamp_ns + iteration)
            f.ingress._retain_physics_pair(current)
            f.ingress._publish_r01a_reset_pair_window({'iteration':iteration, 'stamp_ns':current.stamp_ns})
        token, window = f.ingress._r01a_reset_pair_window
        assert token is old_token
        assert len(window) == 16
        assert [p.iteration for p in window] == list(range(3, 19))
        f.ingress._invalidate_physics_retention()
        current = replace(first, iteration=19, stamp_ns=first.stamp_ns + 19)
        f.ingress._retain_physics_pair(current)
        f.ingress._publish_r01a_reset_pair_window({'iteration':19, 'stamp_ns':current.stamp_ns})
        token, window = f.ingress._r01a_reset_pair_window
        assert token is not old_token
        assert window == (current,)


def test_r01a_published_pair_window_skips_backend_with_r08_callback(source):
    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    f.ingress.on_ground_truth(f.gt())
    def bad_callback(_message):
        raise RuntimeError('callback failed')
    f.ingress.r08_selected_application_callback = bad_callback
    with pytest.raises(RuntimeError, match='callback failed'):
        f.ingress.on_backend(f.backend())
    assert f.ingress._r01a_reset_pair_window is None


def test_r01a_published_pair_window_ignores_poisoned_scan_view(source):
    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    f.ingress._reset_scan_view = object()
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend())
    assert f.ingress._r01a_reset_pair_window is None


def test_r01a_published_pair_window_not_updated_if_oracle_fails(source, monkeypatch):
    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    f.ingress.on_backend(f.backend())
    original = f.ingress._on_ground_truth
    def fail_after_join(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('oracle callback failed after join')
    monkeypatch.setattr(f.ingress, '_on_ground_truth', fail_after_join)
    with pytest.raises(RuntimeError, match='oracle callback failed after join'):
        f.ingress.on_ground_truth(f.gt())
    assert f.ingress._r01a_reset_pair_window is None


def test_r01a_published_pair_window_disabled_by_default(source):
    f = source
    assert not f.ingress._r01a_reset_pair_window_enabled
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend())
    assert f.ingress._r01a_reset_pair_window is None


def test_scan_view_transition_invalidates_retention_before_publication(source):
    f = source
    token = f.ingress._physics_retention_token
    view = f.ingress.reset_scan_view_snapshot()
    lifecycle = copy.deepcopy(f.life)
    lifecycle.sequence += 1
    lifecycle.barrier_stamp = stamp(910_000_000)
    f.ingress.bind_lifecycle(lifecycle)
    assert not f.ingress.is_physics_retention_token_current(token)
    assert not f.ingress.is_reset_scan_view_current(view)


def test_scan_update_and_lifecycle_change_invalidate_retention(source):
    f = source
    token = f.ingress._physics_retention_token
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert not f.ingress.is_physics_retention_token_current(token)
    token = f.ingress._physics_retention_token
    lifecycle = copy.deepcopy(f.life)
    lifecycle.sequence += 1
    lifecycle.episode_generation += 1
    f.ingress.bind_lifecycle(lifecycle)
    assert not f.ingress.is_physics_retention_token_current(token)


def test_measurements_reuses_pair_after_successful_scan_while_lock_held(source):
    import asyncio
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    f = source
    f.ingress._r01a_reset_pair_window_enabled = True
    io = object.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    io._r01a_smoke = True
    io._r06b_measurement_fault = {}
    io.fault_hooks = set()
    io.now = time.monotonic_ns
    io.ros_now = lambda: f.clock.ros
    io.deadline_ns = io.now() + 2_000_000_000
    io.check = lambda **kwargs: None
    io.pause = asyncio.sleep
    io.fresh_reset_scan = lambda **kwargs: NS(stamp_ns=f.clock.ros, received_steady_ns=f.clock.steady)
    io._reset_scan_clearance = lambda _pair, *, geometry_cache=None: 1.0
    events = []
    io.emit = lambda event, facts: events.append((event, facts))
    held, release = threading.Event(), threading.Event()

    def produce(iteration):
        f.advance()
        f.ingress.on_ground_truth(f.gt())
        f.ingress.on_backend(f.backend(iteration=iteration, sequence=iteration))

    def hold_lock():
        with f.ingress.lock:
            held.set()
            assert release.wait(1)

    async def run():
        io._physics_pair_event = asyncio.Event()
        asyncio.get_running_loop().call_soon(produce, 1)
        stream = io.measurements(deadline_ns=io.deadline_ns, after_iteration=0)
        first = await anext(stream)
        produce(2)
        previous_token = f.ingress._physics_retention_token
        previous_pair = f.ingress.physics_pair_for_iteration(2)
        f.advance()
        f.ingress.on_scan(_reset_scan_fixture(f))
        assert not f.ingress.is_physics_retention_token_current(previous_token)
        token, pairs = f.ingress._r01a_reset_pair_window
        assert token is f.ingress._physics_retention_token
        assert pairs[-1] is previous_pair
        thread = threading.Thread(target=hold_lock)
        thread.start()
        assert held.wait(1)
        try:
            second = await asyncio.wait_for(anext(stream), timeout=.1)
            assert not release.is_set()
        finally:
            release.set()
            thread.join(1)
            await stream.aclose()
        assert not thread.is_alive()
        assert (first.iteration, second.iteration) == (1, 2)
        assert first.session_id == second.session_id == 'b23-test'
        recorded = [facts for event, facts in events if event == 'RESET_MEASUREMENT']
        assert [facts['iteration'] for facts in recorded] == [1, 2]
        assert recorded[-1]['reused_published_pair'] is True
        assert recorded[-1]['snapshot_busy_polls'] == 1
    asyncio.run(run())


def _prepare_scan_rebase_pair(f):
    f.ingress._r01a_reset_pair_window_enabled = True
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend())
    return f.ingress._r01a_reset_pair_window


def test_scan_rebase_preserves_old_token_invalid_and_replay(source):
    f = source
    window = _prepare_scan_rebase_pair(f)
    f.advance()
    scan = _reset_scan_fixture(f)
    f.ingress.on_scan(scan)
    current = f.ingress._r01a_reset_pair_window
    assert current[0] is f.ingress._physics_retention_token
    assert not f.ingress.is_physics_retention_token_current(window[0])
    assert current[1] is window[1]
    f.ingress.on_scan(scan)
    assert f.ingress._r01a_reset_pair_window is current


def test_scan_rebase_refuses_invalidated_token_or_missing_retained_pair(source):
    f = source
    window = _prepare_scan_rebase_pair(f)
    with f.ingress.lock:
        f.ingress._invalidate_physics_retention()
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


def test_scan_rebase_refuses_index_identity_mismatch(source):
    f = source
    window = _prepare_scan_rebase_pair(f)
    pair = window[1][0]
    with f.ingress.lock:
        f.ingress._physics_pairs_by_iteration[pair.iteration] = replace(pair)
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


def test_scan_rebase_does_not_revive_evicted_pair(source):
    from collections import deque
    f = source
    window = _prepare_scan_rebase_pair(f)
    first = window[1][0]
    with f.ingress.lock:
        f.ingress.physics_pairs = deque(f.ingress.physics_pairs, maxlen=1)
        f.ingress._retain_physics_pair(replace(first, iteration=2, stamp_ns=first.stamp_ns + 1))
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


def test_scan_rebase_disabled_does_not_retag_window(source):
    f = source
    window = _prepare_scan_rebase_pair(f)
    f.ingress._r01a_reset_pair_window_enabled = False
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


@pytest.mark.parametrize('failure', ['token_changed', 'scan_failed'])
def test_scan_rebase_refuses_interrupted_transition(source, monkeypatch, failure):
    f = source
    window = _prepare_scan_rebase_pair(f)
    original = f.ingress._put
    def altered(*args, **kwargs):
        if failure == 'token_changed':
            f.ingress._invalidate_physics_retention()
        else:
            raise RuntimeError('scan mutation failed')
        return original(*args, **kwargs)
    monkeypatch.setattr(f.ingress, '_put', altered)
    f.advance()
    if failure == 'scan_failed':
        with pytest.raises(RuntimeError, match='scan mutation failed'):
            f.ingress.on_scan(_reset_scan_fixture(f))
    else:
        f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


def test_scan_rebase_does_not_cross_reset(source):
    f = source
    window = _prepare_scan_rebase_pair(f)
    f.ingress.reset_noise(2026102901)
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


def test_scan_rebase_does_not_cross_lifecycle_barrier(source):
    f = source
    window = _prepare_scan_rebase_pair(f)
    lifecycle = copy.deepcopy(f.life)
    lifecycle.sequence += 1
    lifecycle.barrier_stamp = stamp(910_000_000)
    f.ingress.bind_lifecycle(lifecycle)
    f.advance()
    f.ingress.on_scan(_reset_scan_fixture(f))
    assert f.ingress._r01a_reset_pair_window is window
    assert not f.ingress.is_physics_retention_token_current(window[0])


@pytest.mark.parametrize('busy_acquire', [1, 2])
def test_r01a_w1_application_busy_does_not_block_monitor(source, busy_acquire):
    """Chờ exact application bằng try-lock, giữ nguyên proof và deadline."""
    import asyncio
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO, await_r02g_exact_safe_stop_application
    f = source
    receipt = f.receipt(1)
    status = f.backend(iteration=1, sequence=1)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 1
    status.applied_physics_iteration = 1
    status.applied_sim_stamp = stamp(f.clock.ros)
    f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
    original = f.ingress.lock
    first_done, held, release = threading.Event(), threading.Event(), threading.Event()
    loop_tid = threading.get_ident()
    class Lock:
        def __init__(self): self.acquisitions = 0
        def acquire(self, *args, **kwargs):
            success = original.acquire(*args, **kwargs)
            if success and threading.get_ident() == loop_tid: self.acquisitions += 1
            return success
        def release(self):
            original.release()
            if threading.get_ident() == loop_tid and self.acquisitions == 1 and busy_acquire == 2:
                first_done.set()
                assert held.wait(1)
        def __enter__(self): self.acquire(); return self
        def __exit__(self, *_args): self.release()
    f.ingress.lock = Lock()
    def holder():
        if busy_acquire == 2: assert first_done.wait(1)
        with original:
            held.set()
            assert release.wait(1)
    thread = threading.Thread(target=holder)
    thread.start()
    if busy_acquire == 1: assert held.wait(1)
    async def run():
        worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
        worker.ingress = f.ingress
        worker.now = time.monotonic_ns
        worker.deadline_ns = worker.now() + 1_000_000_000
        worker.check = lambda **_kwargs: None
        worker._backend_application_event = asyncio.Event()
        worker._backend_application_waiters = 0
        observed = []
        asyncio.get_running_loop().call_soon(lambda: observed.append(release.is_set()))
        timer = threading.Timer(.04, release.set)
        timer.start()
        try:
            application = await await_r02g_exact_safe_stop_application(worker, receipt=receipt,
                deadline_ns=worker.deadline_ns, route='fixture', nonblocking=True)
        finally:
            release.set()
            timer.join(1)
        assert observed == [False]
        assert application['state'].applied_final_publish_sequence == 1
        assert worker._backend_application_waiters == 0
    asyncio.run(run())
    thread.join(1)
    assert not thread.is_alive()


@pytest.mark.parametrize('invalid', ['lifecycle', 'evicted'])
def test_r01a_w1_application_busy_retry_rechecks_identity(source, invalid):
    f = source
    receipt = f.receipt(1)
    status = f.backend(iteration=1, sequence=1)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 1
    status.applied_physics_iteration = 1
    status.applied_sim_stamp = stamp(f.clock.ros)
    f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
    held, release = threading.Event(), threading.Event()
    def mutate():
        with f.ingress.lock:
            held.set()
            assert release.wait(1)
            if invalid == 'lifecycle':
                f.ingress.lifecycle.episode_generation += 1
            else:
                f.ingress._receipt_views.pop(receipt.final_publish_sequence)
    thread = threading.Thread(target=mutate)
    thread.start()
    assert held.wait(1)
    assert f.ingress.application_for_receipt(receipt, nonblocking=True) is None
    release.set()
    thread.join(1)
    assert not thread.is_alive()
    assert f.ingress.application_for_receipt(receipt, nonblocking=True) is None


@pytest.mark.parametrize('cancel', [False, True])
def test_r01a_w1_application_busy_preserves_deadline_and_cancel(source, cancel):
    import asyncio
    import time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    f = source
    receipt = f.receipt(1)
    held, release = threading.Event(), threading.Event()
    def holder():
        with f.ingress.lock:
            held.set()
            assert release.wait(1)
    thread = threading.Thread(target=holder)
    thread.start()
    assert held.wait(1)
    async def run():
        worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
        worker.ingress = f.ingress
        worker.now = time.monotonic_ns
        worker.deadline_ns = worker.now() + 40_000_000
        worker.check = lambda **_kwargs: None
        worker._backend_application_event = asyncio.Event()
        worker._backend_application_waiters = 0
        task = asyncio.create_task(worker.until_backend_application(
            lambda: f.ingress.application_for_receipt(receipt, nonblocking=True),
            deadline_ns=worker.deadline_ns, phase='fixture busy'))
        try:
            await asyncio.sleep(.005)
            if cancel:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(TimeoutError, match='deadline expired'):
                    await task
            assert worker._backend_application_waiters == 0
        finally:
            release.set()
    asyncio.run(run())
    thread.join(1)
    assert not thread.is_alive()


def test_r01a_w1_application_rechecks_receipt_evicted_between_acquires(source):
    f = source
    receipt = f.receipt(1)
    status = f.backend(iteration=1, sequence=1)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 1
    status.applied_physics_iteration = 1
    status.applied_sim_stamp = stamp(f.clock.ros)
    f.ingress.on_receipt(receipt, received_ns=f.clock.steady)
    f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
    original = f.ingress.lock
    class EvictAfterFirst:
        def __init__(self): self.releases = 0
        def acquire(self, *args, **kwargs): return original.acquire(*args, **kwargs)
        def release(self):
            self.releases += 1
            if self.releases == 1:
                f.ingress._receipt_views.pop(receipt.final_publish_sequence)
            original.release()
    f.ingress.lock = EvictAfterFirst()
    assert f.ingress.application_for_receipt(receipt, nonblocking=True) is None
    assert f.ingress.lock.releases == 2


def test_r01a_clearance_geometry_cache_same_scan_and_rechecks(source, monkeypatch):
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    import rclpy.serialization as serialization
    f = source
    f.advance()
    scan = LaserScan()
    scan.header.frame_id, scan.header.stamp = 'lidar_frame', stamp(f.clock.ros)
    scan.range_min, scan.range_max = .1, 8.
    scan.angle_min, scan.angle_max = -math.pi, math.pi
    scan.angle_increment = (scan.angle_max - scan.angle_min) / 499
    scan.ranges = [2.] * 500
    f.ingress.on_scan(scan)
    io = TrainingWorkerIO.__new__(TrainingWorkerIO)
    io.ingress = f.ingress
    tf = NS(transform=NS(translation=NS(x=0., y=0., z=.14),
        rotation=NS(x=0., y=0., z=0., w=1.)))
    calls = []
    io.safety = NS(_tf_buffer=NS(lookup_transform=lambda *_: calls.append(True) or tf))
    io.asset = {'sensor': {'extrinsic_xyz_m': [0., 0., .14]}}
    cache = {'entry': None, 'hit': False}
    original = math.hypot
    geometry_calls = []
    decoded = []
    deserialize = serialization.deserialize_message
    def counted_decode(raw, message_type):
        decoded.append(message_type)
        return deserialize(raw, message_type)
    monkeypatch.setattr(serialization, 'deserialize_message', counted_decode)
    monkeypatch.setattr(math, 'hypot', lambda *args: geometry_calls.append(1) or original(*args))
    first = io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    second = io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    assert first == second and cache['hit'] and len(geometry_calls) == 500
    assert len(calls) == 2 and decoded == [LaserScan, LaserScan]
    tf.transform.translation.x = .01
    io.asset['sensor']['extrinsic_xyz_m'][0] = .01
    io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    assert not cache['hit'] and len(geometry_calls) == 1000
    f.ingress.profile['robot_bounding_radius_m'] += .01
    io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    assert not cache['hit'] and len(geometry_calls) == 1500
    f.advance()
    scan.header.stamp = stamp(f.clock.ros)
    f.ingress.on_scan(scan)
    io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    assert not cache['hit'] and len(geometry_calls) == 2000
    f.ingress.reset_noise(2026102901)
    with pytest.raises(RuntimeError, match='fresh post-barrier'):
        io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
            _geometry_cache=cache)
    f.advance()
    scan.header.stamp = stamp(f.clock.ros)
    f.ingress.on_scan(scan)
    io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    assert not cache['hit'] and len(geometry_calls) == 2500
    life = copy.deepcopy(f.life)
    life.sequence += 1
    life.episode_generation += 1
    f.ingress.bind_lifecycle(life)
    with pytest.raises(RuntimeError, match='fresh post-barrier'):
        io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
            _geometry_cache=cache)
    f.advance()
    scan.header.stamp = stamp(f.clock.ros)
    f.ingress.on_scan(scan)
    io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
        _geometry_cache=cache)
    assert not cache['hit'] and len(geometry_calls) == 3000
    with pytest.raises(RuntimeError, match='fresh post-barrier'):
        io.scan_clearance(now_ros_ns=f.clock.ros + 1_000_000_000,
            now_steady_ns=f.clock.steady + 1_000_000_000, _geometry_cache=cache)
    io.safety._tf_buffer.lookup_transform = lambda *_: (_ for _ in ()).throw(RuntimeError('TF missing'))
    with pytest.raises(RuntimeError, match='TF missing'):
        io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
            _geometry_cache=cache)
    tf.transform.rotation.x = .1
    io.safety._tf_buffer.lookup_transform = lambda *_: tf
    with pytest.raises(RuntimeError, match='transform differs'):
        io.scan_clearance(now_ros_ns=f.clock.ros, now_steady_ns=f.clock.steady,
            _geometry_cache=cache)


def test_r01a_safety_snapshot_uses_independent_cdr_copies_and_preserves_replay(source, monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    import mecanum_nav_rl.runtime_simulation.local_training_ingress as ingress_module

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    state.intervention_reasons = ['an toàn']
    state.raw_command.linear.x = -0.0
    f.ingress.register_safety_publication(state, source_instance_id=44)
    original = ingress_module.deserialize_message
    calls = []

    def traced(raw, message_type):
        calls.append(raw)
        return original(raw, message_type)

    monkeypatch.setattr(ingress_module, 'deserialize_message', traced)
    f.ingress.on_safety_state(state, r01a_cdr_snapshot=True)
    first = f.ingress.safety_state
    second = f.ingress.safety_states[-1][2]
    assert len(calls) == 2 and calls[0] is calls[1]
    assert first == second == state and first is not second and first is not state
    assert first.header is not second.header and first.raw_command.linear is not second.raw_command.linear
    assert first.intervention_reasons is not second.intervention_reasons
    import math
    assert math.copysign(1., first.raw_command.linear.x) == -1.
    assert math.copysign(1., second.raw_command.linear.x) == -1.
    before = f.ingress.safety_received_ns
    f.advance()
    f.ingress.on_safety_state(state, r01a_cdr_snapshot=True)
    assert f.ingress.safety_received_ns == before
    assert len([1 for event, _ in f.events if event == 'SAFETY_STATE_RECEIVED']) == 1


@pytest.mark.parametrize('failure', ['mismatch', 'exception'])
@pytest.mark.parametrize('failed_call', [1, 2])
def test_r01a_safety_snapshot_failure_is_before_state_mutation(source, monkeypatch, failure, failed_call):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    import mecanum_nav_rl.runtime_simulation.local_training_ingress as ingress_module

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    f.ingress.register_safety_publication(state, source_instance_id=44)
    original = ingress_module.deserialize_message

    calls = []
    def broken(raw, message_type):
        calls.append(raw)
        if len(calls) != failed_call:
            return original(raw, message_type)
        if failure == 'exception':
            raise RuntimeError('decode failure')
        clone = original(raw, message_type)
        clone.motion_permitted = not state.motion_permitted
        return clone

    monkeypatch.setattr(ingress_module, 'deserialize_message', broken)
    before = (f.ingress.safety_state, f.ingress.safety_received_ns, len(f.ingress.safety_states))
    with pytest.raises((ValueError, RuntimeError)):
        f.ingress.on_safety_state(state, r01a_cdr_snapshot=True)
    assert (f.ingress.safety_state, f.ingress.safety_received_ns, len(f.ingress.safety_states)) == before
    assert not any(event == 'SAFETY_STATE_RECEIVED' for event, _ in f.events)


def test_r01a_safety_snapshot_nul_and_default_use_existing_deepcopy(source, monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SafetyState
    import mecanum_nav_rl.runtime_simulation.local_training_ingress as ingress_module

    f = source
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    state = SafetyState()
    state.header.frame_id = 'base_link'
    state.header.stamp = stamp(f.clock.ros)
    state.intervention_reasons = ['abc\x00xyz']
    f.ingress.register_safety_publication(state, source_instance_id=44)
    def no_decode(*args):
        raise AssertionError('fallback must not deserialize')
    monkeypatch.setattr(ingress_module, 'deserialize_message', no_decode)
    f.ingress.on_safety_state(state, r01a_cdr_snapshot=True)
    assert f.ingress.safety_state.intervention_reasons == ['abc\x00xyz']
    state.intervention_reasons = ['plain']
    f.ingress.register_safety_publication(state, source_instance_id=44)
    f.ingress.on_safety_state(state)
    assert f.ingress.safety_state.intervention_reasons == ['plain']
