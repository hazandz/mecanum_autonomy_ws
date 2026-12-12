"""Đối chứng mapping native-first; callback/fence là fixture, không phải BIND."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState


class ReachedApplication(Exception):
    """Đánh dấu production đã đi đến chờ application."""


@pytest.mark.parametrize('mutation', ['none', 'missing', 'publisher', 'key', 'source', 'stamp'])
def test_native_first_requires_exact_returned_receipt(mutation):
    # Oracle độc lập định nghĩa trước: chỉ bốn trường đồng nhất mới qua mapping.
    expected_application_wait = mutation == 'none'
    io = object.__new__(TrainingWorkerIO)
    io._r01a_smoke = True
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
    io.check = lambda **_kwargs: None
    io.read_native_input_watermark = lambda: None
    io._native_safe_stop_ingress = {}
    events = []
    io.emit = lambda name, facts: events.append(name)
    def output(sequence):
        return NS(SOURCE_SAFE_STOP=4, source=4, sequence=sequence,
                  episode_generation=1, reset_epoch=1, runtime_generation=1,
                  twist=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)))
    adapter = NS(scan_period_ns=100_000_000, stream_enabled=True, policy_hold=True,
                 last_output=output(62),
                 node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=1_970_000_000))))
    def tick():
        adapter.last_output = output(63)
        adapter.safe_stop_sequence = 63
        clock['ros'] = 1_970_000_000
        key = ('77', '63', '63', '1970000000')
        io._native_safe_stop_ingress[key] = {
            'kind': 'B23_SAFE_STOP_RECEIPT_INGRESS',
            'fields': {'publisher': '77', 'key': '63', 'source_sequence': '63',
                       'stamp_ns': '1970000000', 'receive_ns': str(io.now() - 1_000_000)}}
    adapter.tick = tick
    io.safety = NS(local_training=adapter)
    callback_rows = []
    async def after_native(aligned):
        callback_rows.append(aligned['receipt'] is None)
        values = {'final_publisher_instance_id': 77, 'final_publish_sequence': 63,
                  'source_sequence': 63, 'publish_stamp_ns': 1_970_000_000,
                  'received_steady_ns': io.now()}
        field = {'publisher': 'final_publisher_instance_id', 'key': 'final_publish_sequence',
                 'source': 'source_sequence', 'stamp': 'publish_stamp_ns'}.get(mutation)
        if field:
            values[field] += 1
        return {'selected_receipt': None if mutation == 'missing' else NS(**values)}
    original_until = io.until
    phases = []
    async def bounded_until(predicate, **kwargs):
        phases.append(kwargs['phase'])
        if kwargs['phase'] == 'exact post-cutoff SAFE_STOP application in POLICY bind window':
            raise ReachedApplication()
        return await original_until(predicate, **kwargs)
    io.until = bounded_until
    async def pause(_duration):
        clock['steady'] = io.deadline_ns
    io.pause = pause
    expected = ReachedApplication if expected_application_wait else RuntimeError
    with pytest.raises(expected) as error:
        asyncio.run(io.align_policy_step_launch_window(
            deadline_ns=io.deadline_ns,
            zero_witness={'receipt': NS(final_publish_sequence=62), 'received_ns': io.now()},
            launch_window_ns=(25_000_000, 35_000_000),
            receipt_window_ns=(25_000_000, 35_000_000), force_alignment=True,
            max_native_age_ns=100_000_000,
            force_safe_stop_tick_window_ns=(25_000_000, 35_000_000),
            after_native_ingress=after_native, require_current_output_match=True))
    assert callback_rows == [True]
    reached = 'exact post-cutoff SAFE_STOP application in POLICY bind window' in phases
    assert reached is expected_application_wait
    if expected_application_wait:
        assert events.count('POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF') == 1
    else:
        assert str(error.value) == 'R08 native-first bind did not return its exact ROS SAFE_STOP receipt'
        assert 'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF' not in events
