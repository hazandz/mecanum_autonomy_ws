"""Oracle độc lập cho một forced tick trong scheduler ảo đơn giản.

Không có tick định kỳ hay DDS; đây không phải oracle cho matrix policy 270 lịch.
"""
import asyncio
from types import SimpleNamespace as NS

import pytest

from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState


@pytest.mark.parametrize('delay_ticks,final_delay_ms', [
    (delay, final) for delay in range(3) for final in (0, 10, 20)
])
def test_one_forced_tick_feasibility(delay_ticks, final_delay_ms):
    # Scheduler fixture xử lý physics trước khi pause trả điều khiển. Một delay
    # dương khiến clock ROS rời vị trí 30 ms trước cutoff ngay ở lần poll kế.
    expected_direct = delay_ticks == 0 and final_delay_ms == 0
    io = object.__new__(TrainingWorkerIO)
    io._r01a_smoke = True
    life = SafetyLifecycleState()
    life.episode_generation = life.reset_epoch = life.runtime_generation = 1
    io.ingress = NS(receipts=[], lifecycle=life, backend_state=NS(fault_flags=0, paused=False))
    io.final = NS(publisher_instance_id=77)
    clock = {'ros': 1_850_000_000, 'steady': 1_000_000_000_000, 'calls': 0, 'pauses': 0}

    def ros_now():
        clock['calls'] += 1
        if clock['calls'] == 2:
            clock['ros'] = 1_960_000_000
        return clock['ros']

    io.ros_now = ros_now
    io.now = lambda: clock['steady']
    io.deadline_ns = clock['steady'] + 100_000_000
    io.check = lambda **_kwargs: None
    io.read_native_input_watermark = lambda: None
    io._native_safe_stop_ingress = {}
    io.emit = lambda *_args: None

    def output(seq):
        return NS(SOURCE_SAFE_STOP=4, source=4, sequence=seq, source_instance_id=44,
                  episode_generation=1, reset_epoch=1, runtime_generation=1,
                  twist=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)))

    adapter = NS(scan_period_ns=100_000_000, stream_enabled=True, policy_hold=True,
                 last_output=output(62),
                 node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=1_970_000_000))))
    total_delay_ns = (final_delay_ms + 10 * delay_ticks) * 1_000_000

    def add_native():
        # Final ở cùng mốc physics chạy trước physics theo thứ tự fixture.
        stamp = 1_970_000_000 + max(0, final_delay_ms // 10 - 1) * 10_000_000
        key = ('77', '63', '63', str(stamp))
        io._native_safe_stop_ingress[key] = {
            'kind': 'B23_SAFE_STOP_RECEIPT_INGRESS',
            'fields': {'publisher': '77', 'key': '63', 'source_sequence': '63',
                       'stamp_ns': str(stamp), 'receive_ns': str(clock['steady'])},
        }

    def tick():
        adapter.last_output = output(63)
        adapter.safe_stop_sequence = 63
        clock['ros'] = 1_970_000_000
        if total_delay_ns == 0:
            add_native()

    adapter.tick = tick
    io.safety = NS(local_training=adapter)

    async def pause(_duration):
        clock['pauses'] += 1
        if clock['pauses'] == 1:
            elapsed = max(10_000_000, total_delay_ns)
            clock['steady'] += elapsed
            clock['ros'] = 1_970_000_000 + elapsed
            if total_delay_ns:
                add_native()
        else:
            clock['steady'] = io.deadline_ns

    io.pause = pause

    class ReachedBind(Exception):
        pass

    async def after_native(_aligned):
        raise ReachedBind()

    expected_error = ReachedBind if expected_direct else TimeoutError
    with pytest.raises(expected_error):
        asyncio.run(io.align_policy_step_launch_window(
            deadline_ns=io.deadline_ns, zero_witness={},
            launch_window_ns=(25_000_000, 35_000_000),
            receipt_window_ns=(25_000_000, 35_000_000), force_alignment=True,
            max_native_age_ns=100_000_000,
            force_safe_stop_tick_window_ns=(25_000_000, 35_000_000),
            after_native_ingress=after_native, require_current_output_match=True))
