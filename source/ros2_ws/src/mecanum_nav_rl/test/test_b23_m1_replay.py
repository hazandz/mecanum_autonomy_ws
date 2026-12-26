"""M1: lịch ảo kiểm đường chọn native của POLICY, không chạy Gazebo.

Fixture không thay thế BIND/APPLY/B1, không xác nhận liveness hệ thống.
"""
import asyncio
import itertools
from types import SimpleNamespace as NS

import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState

PHYSICS_NS = 10_000_000
PERIOD_NS = 100_000_000
SCHEDULES = list(itertools.product(range(0, 100, 10), range(3), (-10, 0, 10), (-10, 0, 10)))


def expected_selection(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms):
    """Mô hình tính trước độc lập; không gọi helper/code production.

    Clock worker tăng 10ms theo nhịp vật lý; Safety chỉ lệch pha trigger,
    header Final dùng clock worker cộng offset Final riêng. Không có tick
    định kỳ hay DDS backlog trong mô hình này.
    """
    start = 1_800_000_000 + phase_ms * 1_000_000
    phase = start % PERIOD_NS
    target = start + (PERIOD_NS - phase if phase else 0)
    lead = max(0, safety_offset_ms * 1_000_000)
    ticked = None
    witness = None
    for elapsed in range(0, 400_000_000, 500_000):
        ros = start + (elapsed // PHYSICS_NS) * PHYSICS_NS
        remaining = PERIOD_NS - ros % PERIOD_NS if ros % PERIOD_NS else 0
        if witness is not None:
            stamp, due = witness
            age = elapsed - due
            stamp_rem = PERIOD_NS - stamp % PERIOD_NS if stamp % PERIOD_NS else 0
            if (elapsed >= due and 0 <= age <= 100_000_000 and stamp > target
                    and stamp // PERIOD_NS == ros // PERIOD_NS
                    and 25_000_000 <= remaining <= 35_000_000
                    and 25_000_000 <= stamp_rem <= 35_000_000):
                return True
        window = ros // PERIOD_NS
        if (ros > target and window >= target // PERIOD_NS and window != ticked
                and 25_000_000 + lead <= remaining <= 35_000_000 + lead):
            ticked = window
            stamp = ros + final_offset_ms * 1_000_000
            due = elapsed + delay_ticks * PHYSICS_NS
            witness = (stamp, due)
            stamp_rem = PERIOD_NS - stamp % PERIOD_NS if stamp % PERIOD_NS else 0
            if (delay_ticks == 0 and stamp > target and stamp // PERIOD_NS == window
                    and 25_000_000 <= remaining <= 35_000_000
                    and 25_000_000 <= stamp_rem <= 35_000_000):
                return True
    return False


def test_m1_reference_matrix_has_both_outcomes():
    outcomes = [expected_selection(*case) for case in SCHEDULES]
    assert len(outcomes) == 270
    assert outcomes.count(True) == 40
    assert outcomes.count(False) == 230



class VirtualClocks:
    """Hai đồng hồ độc lập; ROS có thể đứng yên khi steady tiến."""
    def __init__(self, ros_start, steady_start):
        self.ros_start = ros_start
        self.steady_start = steady_start
        self.ros_elapsed = 0
        self.steady_elapsed = 0

    def advance(self, *, ros_ns=0, steady_ns=0):
        assert ros_ns >= 0 and steady_ns >= 0
        self.ros_elapsed += ros_ns
        self.steady_elapsed += steady_ns

    def ros(self):
        return self.ros_start + (self.ros_elapsed // PHYSICS_NS) * PHYSICS_NS

    def steady(self):
        return self.steady_start + self.steady_elapsed


def test_virtual_ros_and_steady_clocks_can_advance_independently():
    clock = VirtualClocks(1_800_000_000, 2_000_000_000_000)
    clock.advance(steady_ns=20_000_000)
    assert clock.ros() == 1_800_000_000 and clock.steady() == 2_000_020_000_000
    clock.advance(ros_ns=30_000_000)
    assert clock.ros() == 1_830_000_000 and clock.steady() == 2_000_020_000_000


class Selected(Exception):
    def __init__(self, aligned):
        self.aligned = aligned


def run_alignment_schedule(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms, *, writer_delay_ns=0, after_selection=None):
    """270 lịch: gọi alignment/until thật; clock, native và publisher là port giả."""
    io = object.__new__(TrainingWorkerIO)
    io._r01a_smoke = True
    life = SafetyLifecycleState()
    life.episode_generation = life.reset_epoch = life.runtime_generation = 1
    io.ingress = NS(receipts=[], lifecycle=life, backend_state=NS(fault_flags=0, paused=False))
    io.final = NS(publisher_instance_id=77)
    state = {'sequence':62, 'pending':[], 'events':[], 'selected':None}
    ros_start = 1_800_000_000 + phase_ms * 1_000_000
    steady_start = 2_000_000_000_000
    clocks = VirtualClocks(ros_start, steady_start)
    io.now = clocks.steady
    io.ros_now = clocks.ros
    io.deadline_ns = steady_start + 400_000_000
    io.check = lambda **kwargs: None
    def emit(name, facts):
        state['events'].append((name, facts))
        if name == 'POLICY_BIND_ALIGNMENT_FORCED_REAL_SAFE_STOP_TICK':
            clocks.advance(steady_ns=writer_delay_ns)
    io.emit = emit
    io._native_safe_stop_ingress = {}
    def output(seq):
        return NS(SOURCE_SAFE_STOP=4, source=4, sequence=seq, episode_generation=1,
                  reset_epoch=1, runtime_generation=1,
                  twist=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)))
    adapter = NS(scan_period_ns=PERIOD_NS, stream_enabled=True, policy_hold=True,
                 safe_stop_sequence=62, last_output=output(62),
                 node=NS(get_clock=lambda: NS(now=lambda: NS(
                     nanoseconds=io.ros_now() + safety_offset_ms * 1_000_000))))
    def tick():
        state['sequence'] += 1
        seq = state['sequence']
        adapter.safe_stop_sequence = seq
        adapter.last_output = output(seq)
        stamp = io.ros_now() + final_offset_ms * 1_000_000
        due = io.now() + delay_ticks * PHYSICS_NS
        state['pending'].append((seq, stamp, due))
    adapter.tick = tick
    io.safety = NS(local_training=adapter)
    def read():
        for seq, stamp, due in state['pending']:
            if io.now() < due:
                continue
            key = ('77', str(seq), str(seq), str(stamp))
            io._native_safe_stop_ingress[key] = {
                'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
                'fields':{'publisher':'77', 'key':str(seq), 'source_sequence':str(seq),
                          'stamp_ns':str(stamp), 'receive_ns':str(due)}}
    io.read_native_input_watermark = read
    async def pause(seconds):
        assert seconds > 0
        step = max(1, round(seconds * 1_000_000_000))
        clocks.advance(ros_ns=step, steady_ns=step)
    io.pause = pause
    async def selected(aligned):
        state['selected'] = aligned
        if after_selection is not None:
            await after_selection(aligned)
        raise Selected(aligned)
    async def run():
        expected = expected_selection(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms)
        try:
            await io.align_policy_step_launch_window(deadline_ns=io.deadline_ns,
                zero_witness={}, launch_window_ns=(25_000_000, 35_000_000),
                receipt_window_ns=(25_000_000, 35_000_000), force_alignment=True,
                max_native_age_ns=100_000_000,
                force_safe_stop_tick_window_ns=(25_000_000, 35_000_000),
                after_native_ingress=selected, require_current_output_match=True)
        except Selected as found:
            if not writer_delay_ns:
                assert expected, 'Mô hình độc lập dự báo timeout'
            a = found.aligned
            assert a['source_sequence'] == adapter.last_output.sequence
            assert a['native_key'] == ('77', str(a['final_publish_sequence']),
                                       str(a['source_sequence']), str(a['publish_stamp_ns']))
            assert 0 <= io.now() - a['native_receive_ns'] <= 100_000_000
            assert a['publish_stamp_ns'] // PERIOD_NS == io.ros_now() // PERIOD_NS
            assert 25_000_000 <= PERIOD_NS - a['publish_stamp_ns'] % PERIOD_NS <= 35_000_000
            return 'selected', io.now() - a['native_receive_ns']
        except TimeoutError as error:
            assert str(error) == ('post-cutoff native SAFE_STOP ingress with POLICY bind window: deadline expired')
            if not writer_delay_ns:
                assert not expected, 'Mô hình độc lập dự báo chọn được receipt'
            assert state['selected'] is None
            assert io.now() >= io.deadline_ns
            return 'timeout', None
    return asyncio.run(run())


@pytest.mark.parametrize('phase_ms,delay_ticks,safety_offset_ms,final_offset_ms', SCHEDULES)
def test_m1_virtual_schedule_uses_production_alignment(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms):
    run_alignment_schedule(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms)


def test_m1_slow_writer_same_schedule_keeps_witness_age_visible():
    fast = run_alignment_schedule(0, 0, 0, 0)
    slow = run_alignment_schedule(0, 0, 0, 0, writer_delay_ns=21_000_000)
    assert fast == ('selected', 0)
    assert slow[0] == 'selected' and slow[1] > 20_000_000


@pytest.mark.parametrize('age,valid', [(19_999_999,True),(20_000_000,True),(20_000_001,False)])
def test_m1_native_prebind_20ms_boundary(age, valid):
    from mecanum_nav_rl.runtime_simulation.b23_runner import r08_zero_application_has_watchdog_headroom
    assert r08_zero_application_has_watchdog_headroom(age) is valid


@pytest.mark.parametrize('age,valid', [(99_999_999,True),(100_000_000,True),(100_000_001,False)])
def test_m1_native_watchdog_100ms_boundary(age, valid):
    from mecanum_nav_rl.runtime_simulation.b23_runner import native_zero_ingress_is_fresh
    assert native_zero_ingress_is_fresh(1_000_000_000,1_000_000_000-age,max_age_ns=100_000_000) is valid


@pytest.mark.parametrize('age,valid', [(199_999_999,True),(200_000_000,True),(200_000_001,False)])
@pytest.mark.parametrize('clock', ['ros','steady'])
def test_m1_measurement_dual_clock_200ms_boundary(age, valid, clock):
    from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness
    kwargs = dict(source_ros_ns=1_000_000_000, now_ros_ns=1_000_000_000,
                  receive_steady_ns=2_000_000_000, now_steady_ns=2_000_000_000,
                  max_age_ns=200_000_000)
    kwargs['now_ros_ns' if clock == 'ros' else 'now_steady_ns'] += age
    if valid:
        validate_dual_clock_freshness(**kwargs)
    else:
        with pytest.raises(ValueError,match='exceeds'):
            validate_dual_clock_freshness(**kwargs)


@pytest.mark.parametrize('residence,valid', [(39_999_999,True),(40_000_000,True),(40_000_001,False)])
def test_m1_r02b_gate_residence_40ms_boundary(tmp_path, residence, valid):
    import json
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r02_policy_order
    receipt_ns = 1_002_600_000
    rows = [
        {'kind':'B23_POLICY_RECEIPT_INGRESS','fields':{'step':'1','sequence':'53','receive_ns':str(receipt_ns)}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{'receive_ns':'1000000000','processed_ns':str(receipt_ns+1)}},
        {'kind':'B23_RECEIPT_GATE_RESULT','fields':{'source':'1','key':'53','disposition':'3',
             'reason':'accepted_once','steady_ns':str(receipt_ns+residence)}},
    ]
    (tmp_path/'native-events.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
    if valid:
        result = verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=999_999_999)
        assert result['receipt_residence_ns'] == residence
    else:
        with pytest.raises(RuntimeError, match='40 ms bounded gate hold'):
            verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=999_999_999)


@pytest.mark.parametrize('phase_ms,delay_ticks,safety_offset_ms,final_offset_ms', SCHEDULES)
def test_m1_schedules_reach_real_b1_begin_bind_ack_then_abort_or_timeout(
        phase_ms, delay_ticks, safety_offset_ms, final_offset_ms):
    """40 lịch chọn nối B1 thật/control session; 230 timeout không mở B1."""
    import importlib.util
    from pathlib import Path
    from mecanum_nav_rl.core.episode_lifecycle import EpisodeLifecycle
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import LocalTrainingB1Adapter
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

    def load(name, filename):
        path = Path(__file__).resolve().parent / filename
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    core_fixture = load('m1_real_b1_core_fixture', 'test_episode_lifecycle.py')
    control_fixture = load('m1_real_control_fixture', 'test_local_training_coordinator.py')
    lifecycle = EpisodeLifecycle()
    identity = EpisodeLifecycleIdentity(1, 1, 1)
    core_fixture._commit_reset(lifecycle, identity)
    b1 = object.__new__(LocalTrainingB1Adapter)
    b1.lifecycle = lifecycle
    b1.ingress = NS(identity=NS(session_id='session'), policy_source_id=33)
    session, client, clock, events = control_fixture.setup()
    before = lifecycle.snapshot
    async def bind_then_abort(aligned):
        assert aligned['source_sequence'] >= 63
        token = b1.begin_step()
        assert token.identity == identity
        try:
            ack = await session.transact(Control.Request.OP_BIND_PENDING_STEP,
                deadline_ns=clock.ns + 1_000_000_000,
                pending_step_index=token.step_index,
                pending_source_sequence=token.step_index,
                pending_transition_id=token.transition_id)
            assert ack.response.result == Control.Response.RESULT_APPLIED
            assert session.revision == 1
            assert len(client.raw) == 1
        finally:
            aborted = lifecycle.abort_step('M1 giả lập dừng trước application')
            assert aborted.snapshot.step_index == before.step_index
            assert not aborted.snapshot.step_in_progress
            inhibited = await session.transact(Control.Request.OP_INHIBIT,
                deadline_ns=clock.ns + 1_000_000_000)
            assert inhibited.response.result == Control.Response.RESULT_APPLIED
            assert not session.owned_calls
    outcome = run_alignment_schedule(phase_ms, delay_ticks, safety_offset_ms,
                                     final_offset_ms, after_selection=bind_then_abort)
    selected_expected = expected_selection(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms)
    assert (outcome[0] == 'selected') is selected_expected
    assert [name for name, _ in events].count('CONTROL_REQUEST') == 2 * int(selected_expected)
    assert [name for name, _ in events].count('ACK_OBSERVED') == 2 * int(selected_expected)
    assert lifecycle.snapshot.step_index == before.step_index
    assert not lifecycle.snapshot.step_in_progress


@pytest.mark.parametrize('fault', ['bad_backend_identity', 'rejected', 'queued_timeout'])
def test_m1_selected_bind_fault_aborts_b1_and_inhibits(fault):
    """Một lịch đã chọn; ACK giả sai/reject/QUEUED không được commit."""
    import importlib.util
    from pathlib import Path
    from mecanum_nav_rl.core.episode_lifecycle import EpisodeLifecycle
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import LocalTrainingB1Adapter
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

    def load(name, filename):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    core = load('m1_fault_core', 'test_episode_lifecycle.py')
    controls = load('m1_fault_control', 'test_local_training_coordinator.py')
    lifecycle = EpisodeLifecycle()
    core._commit_reset(lifecycle, EpisodeLifecycleIdentity(1, 1, 1))
    b1 = object.__new__(LocalTrainingB1Adapter)
    b1.lifecycle = lifecycle
    b1.ingress = NS(identity=NS(session_id='session'), policy_source_id=33)
    def respond(req):
        if req.operation == req.OP_INHIBIT:
            return controls.response(req)
        if fault == 'rejected':
            return controls.response(req, Control.Response.RESULT_REJECTED)
        if fault == 'queued_timeout':
            return controls.response(req, Control.Response.RESULT_QUEUED)
        result = controls.response(req)
        result.backend_instance_id += 1
        return result
    session, client, clock, events = controls.setup(respond)
    original_step = lifecycle.snapshot.step_index
    async def bad_bind_then_abort(_aligned):
        token = b1.begin_step()
        try:
            with pytest.raises((RuntimeError, TimeoutError)):
                await session.transact(Control.Request.OP_BIND_PENDING_STEP,
                    deadline_ns=clock.ns + 10_000_000, pending_step_index=token.step_index,
                    pending_source_sequence=token.step_index,
                    pending_transition_id=token.transition_id)
        finally:
            aborted = lifecycle.abort_step('M1 ACK không hợp lệ')
            assert aborted.snapshot.step_index == original_step
            inhibited = await session.transact(Control.Request.OP_INHIBIT,
                                                deadline_ns=clock.ns+1_000_000_000)
            assert inhibited.response.result == Control.Response.RESULT_APPLIED
            assert not session.owned_calls
    assert run_alignment_schedule(0, 0, 0, 0, after_selection=bad_bind_then_abort)[0] == 'selected'
    assert lifecycle.snapshot.step_index == original_step
    assert not lifecycle.snapshot.step_in_progress
    assert [name for name, _ in events].count('ACK_OBSERVED') == 1


def test_m1_cancel_pending_bind_then_inhibit_and_reap_owned_call():
    """Cancel client không chứng minh native cancel; INHIBIT dùng ACK giả."""
    import importlib.util
    from pathlib import Path
    from mecanum_nav_rl.core.episode_lifecycle import EpisodeLifecycle
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import (
        BackendControlSession, BackendSessionIdentity, LocalTrainingB1Adapter)
    from mecanum_nav_rl.runtime_simulation.local_training_ports import LocalTrainingBackendControlPort
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    def load(name, filename):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    core = load('m1_cancel_core', 'test_episode_lifecycle.py')
    controls = load('m1_cancel_control', 'test_local_training_coordinator.py')
    lifecycle = EpisodeLifecycle()
    core._commit_reset(lifecycle, EpisodeLifecycleIdentity(1, 1, 1))
    b1 = object.__new__(LocalTrainingB1Adapter)
    b1.lifecycle = lifecycle
    b1.ingress = NS(identity=NS(session_id='session'), policy_source_id=33)
    entered = None
    pending = []
    class Client:
        def call_async(self, request):
            future = asyncio.get_running_loop().create_future()
            if request.operation == request.OP_INHIBIT:
                future.set_result(controls.response(request))
            else:
                pending.append(future)
            return future
    async def callback(_aligned):
        nonlocal entered
        entered = asyncio.Event()
        async def pause(_seconds):
            entered.set()
            await asyncio.Event().wait()
        clock = controls.Clock()
        session = BackendControlSession(LocalTrainingBackendControlPort(Client()),
            BackendSessionIdentity('session', 'a'*64, 'b'*64, 7, 8),
            emit=lambda *_:None, now_ns=clock.now, pause=pause)
        token = b1.begin_step()
        task = asyncio.create_task(session.transact(Control.Request.OP_BIND_PENDING_STEP,
            deadline_ns=clock.ns+1_000_000_000, pending_step_index=token.step_index,
            pending_source_sequence=token.step_index, pending_transition_id=token.transition_id))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(session.owned_calls) == 1 and not pending[0].done()
        lifecycle.abort_step('M1 cancel')
        ack = await session.inhibit(deadline_ns=clock.ns+1_000_000_000)
        assert ack.response.result == Control.Response.RESULT_APPLIED
        session.cancel_pending_calls()
        assert pending[0].cancelled() and not session.owned_calls
    assert run_alignment_schedule(0, 0, 0, 0, after_selection=callback)[0] == 'selected'
    assert lifecycle.snapshot.step_index == 0 and not lifecycle.snapshot.step_in_progress


def test_m1_selected_bind_rejects_b1_receipt_with_wrong_transition():
    """Sau BIND giả APPLIED, receipt UUID sai bị core B1 abort, không commit."""
    import importlib.util
    from pathlib import Path
    from dataclasses import replace
    from mecanum_nav_rl.core.episode_lifecycle import EpisodeLifecycle, EpisodeOperationStatus
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity, TransitionIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import LocalTrainingB1Adapter
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    def load(name, filename):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    core = load('m1_uuid_core', 'test_episode_lifecycle.py')
    controls = load('m1_uuid_control', 'test_local_training_coordinator.py')
    lifecycle = EpisodeLifecycle()
    identity = EpisodeLifecycleIdentity(1, 1, 1)
    core._commit_reset(lifecycle, identity)
    b1 = object.__new__(LocalTrainingB1Adapter)
    b1.lifecycle = lifecycle
    b1.ingress = NS(identity=NS(session_id='session'), policy_source_id=33)
    session, client, clock, events = controls.setup()
    async def bad_receipt(_aligned):
        token = b1.begin_step()
        ack = await session.transact(Control.Request.OP_BIND_PENDING_STEP,
            deadline_ns=clock.ns+1_000_000_000, pending_step_index=token.step_index,
            pending_source_sequence=token.step_index, pending_transition_id=token.transition_id)
        assert ack.response.result == Control.Response.RESULT_APPLIED
        candidate = core._step_candidate(identity, transition_id=token.transition_id)
        bad_token = TransitionIdentity(identity, token.step_index, 'wrong-transition')
        candidate = replace(candidate, transition_identity=token,
                            command_receipt=replace(candidate.command_receipt,
                                                    transition_identity=bad_token))
        result = lifecycle.commit_step(candidate)
        assert result.status is EpisodeOperationStatus.STEP_ABORT
        assert result.snapshot.committed_transition_ids == ()
        assert result.snapshot.consumed_receipt_ids == ()
        await session.inhibit(deadline_ns=clock.ns+1_000_000_000)
        assert not session.owned_calls
    assert run_alignment_schedule(0, 0, 0, 0, after_selection=bad_receipt)[0] == 'selected'
    assert lifecycle.snapshot.step_index == 0


def test_m1_one_schedule_reaches_real_b1_core_commit_with_fixture_facts():
    """Một lịch đến core STEP_COMMITTED; ACK/contact/receipt là facts giả lập."""
    import importlib.util
    from pathlib import Path
    from mecanum_nav_rl.core.episode_lifecycle import EpisodeLifecycle, EpisodeOperationStatus
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import LocalTrainingB1Adapter
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    def load(name, filename):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    core = load('m1_commit_core', 'test_episode_lifecycle.py')
    controls = load('m1_commit_control', 'test_local_training_coordinator.py')
    lifecycle = EpisodeLifecycle()
    identity = EpisodeLifecycleIdentity(1, 1, 1)
    core._commit_reset(lifecycle, identity)
    b1 = object.__new__(LocalTrainingB1Adapter)
    b1.lifecycle = lifecycle
    b1.ingress = NS(identity=NS(session_id='session'), policy_source_id=33)
    session, client, clock, events = controls.setup()
    async def bind_and_commit(_aligned):
        token = b1.begin_step()
        ack = await session.transact(Control.Request.OP_BIND_PENDING_STEP,
            deadline_ns=clock.ns+1_000_000_000, pending_step_index=token.step_index,
            pending_source_sequence=token.step_index, pending_transition_id=token.transition_id)
        assert ack.response.result == Control.Response.RESULT_APPLIED
        candidate = core._step_candidate(identity, transition_id=token.transition_id)
        staged = lifecycle.stage_contact_candidate(core._contact(lifecycle, 'm1-contact'))
        assert staged.status is EpisodeOperationStatus.CONTACT_STAGED
        result = lifecycle.commit_step(candidate)
        assert result.status is EpisodeOperationStatus.STEP_COMMITTED
        assert result.snapshot.step_index == 1
        assert token.transition_id in result.snapshot.committed_transition_ids
        await session.inhibit(deadline_ns=clock.ns+1_000_000_000)
        assert not session.owned_calls
    assert run_alignment_schedule(0, 0, 0, 0, after_selection=bind_and_commit)[0] == 'selected'
    assert lifecycle.snapshot.step_index == 1
