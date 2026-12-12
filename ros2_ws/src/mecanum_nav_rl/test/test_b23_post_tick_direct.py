"""Đối chứng native SAFE_STOP sẵn ngay sau forced tick."""
import asyncio
from types import SimpleNamespace as NS
import pytest
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState


@pytest.mark.parametrize('mode', ['ready', 'stale', 'outside', 'missing', 'superseded', 'unhealthy', 'other_case', 'writer_error'])
def test_post_tick_checks_native_before_next_poll(mode):
    io = object.__new__(TrainingWorkerIO)
    io._r01a_smoke = mode != 'other_case'
    life = SafetyLifecycleState()
    life.episode_generation = life.reset_epoch = life.runtime_generation = 1
    io.ingress = NS(receipts=[], lifecycle=life, backend_state=NS(fault_flags=0, paused=False))
    io.final = NS(publisher_instance_id=77)
    clock = {'ros': 1_850_000_000, 'calls': 0, 'steady': 1_000_000_000_000}
    def ros_now():
        clock['calls'] += 1
        if clock['calls'] == 2:
            clock['ros'] = 1_960_000_000
        return clock['ros']
    io.ros_now = ros_now
    io.now = lambda: clock['steady']
    io.deadline_ns = 1_010_000_000_000
    io.check = lambda **kwargs: None
    io.read_native_input_watermark = lambda: None
    io._native_safe_stop_ingress = {}
    events = []
    def emit(name, facts):
        events.append(name)
        if mode == 'writer_error' and name == 'POLICY_BIND_ALIGNMENT_FORCED_REAL_SAFE_STOP_TICK':
            raise RuntimeError('writer failed')
    io.emit = emit
    def output(seq):
        return NS(SOURCE_SAFE_STOP=4, source=4, sequence=seq, episode_generation=1,
                  reset_epoch=1, runtime_generation=1,
                  twist=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)))
    adapter = NS(scan_period_ns=100_000_000, stream_enabled=True, policy_hold=True,
                 last_output=output(62), node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=1_970_000_000))))
    def tick():
        adapter.last_output = output(63)
        adapter.safe_stop_sequence = 63
        clock['ros'] = 1_970_000_000
        stamp = '1960000000' if mode == 'outside' else '1970000000'
        key = ('77', '63', '63', stamp)
        if mode != 'missing':
            io._native_safe_stop_ingress[key] = {'kind':'B23_SAFE_STOP_RECEIPT_INGRESS', 'fields': {'publisher':'77', 'key':'63', 'source_sequence':'63', 'stamp_ns':stamp, 'receive_ns': str(io.now()-(21_000_000 if mode == 'stale' else 1_000_000))}}
        if mode == 'superseded':
            adapter.last_output = output(64)
        elif mode == 'unhealthy':
            io.ingress.backend_state.fault_flags = 1
    adapter.tick = tick
    io.safety = NS(local_training=adapter)
    class ReachedBind(Exception):
        pass
    async def after_native(aligned):
        assert aligned['source_sequence'] == 63
        raise ReachedBind()
    async def pause(_duration):
        adapter.last_output = output(64)
        clock['steady'] = io.deadline_ns
    io.pause = pause
    expected = ReachedBind if mode == 'ready' else (RuntimeError if mode == 'writer_error' else TimeoutError)
    with pytest.raises(expected):
        asyncio.run(io.align_policy_step_launch_window(deadline_ns=io.deadline_ns,
            zero_witness={}, launch_window_ns=(25_000_000,35_000_000),
            receipt_window_ns=(25_000_000,35_000_000), force_alignment=True,
            max_native_age_ns=100_000_000,
            force_safe_stop_tick_window_ns=(25_000_000,35_000_000),
            after_native_ingress=after_native, require_current_output_match=True))
    assert events.count('POLICY_BIND_ALIGNMENT_FORCED_REAL_SAFE_STOP_TICK') == 1


def test_forced_tick_marker_queue_bypasses_emit_lock_and_propagates_error():
    import threading
    io = object.__new__(TrainingWorkerIO)
    io._r01a_smoke = True
    io._emit_lock = threading.RLock()
    io.events = []
    delivered = []
    io._event_sink = lambda name, facts: delivered.append((name, facts))
    done = threading.Event()
    def send():
        io._emit('POLICY_BIND_ALIGNMENT_FORCED_REAL_SAFE_STOP_TICK', {'safe_stop_sequence':63})
        done.set()
    with io._emit_lock:
        thread = threading.Thread(target=send)
        thread.start()
        assert done.wait(1)
    thread.join(1)
    assert len(delivered) == 1 and not io.events
    def fail(*args):
        raise RuntimeError('writer failed')
    io._event_sink = fail
    with pytest.raises(RuntimeError, match='writer failed'):
        io._emit('POLICY_BIND_ALIGNMENT_FORCED_REAL_SAFE_STOP_TICK', {'safe_stop_sequence':63})
