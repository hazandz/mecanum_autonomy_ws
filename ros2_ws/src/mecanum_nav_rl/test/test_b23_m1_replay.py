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


def run_alignment_schedule(phase_ms, delay_ticks, safety_offset_ms, final_offset_ms, *, writer_delay_ns=0):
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
