"""Injected reset service tests; never create ROS context or service client."""
from dataclasses import replace

from mecanum_nav_rl.simulation.local_training_reset import (
    AppliedZeroReceiptFact,
    LocalTrainingResetAdapter,
    ResetMeasurement,
    ResetTarget,
    RosGazeboResetServices,
)

import pytest


def _measurement(iteration=1, stamp=0):
    return ResetMeasurement(
        iteration, stamp, 0, 0, 0.10, 0, 0, 0,
        (0, 0, 0), (0, 0, 0), True, False, True,
        'run-1', 'a' * 64, 7, 2, 0, 3, 4,
    )


class Services:
    """Capture reset service requests without ROS clients."""

    def __init__(self):
        """Initialize the call record."""
        self.calls = []

    def control_world(self, **kwargs):
        """Record a world control request and acknowledge it."""
        self.calls.append(('control', kwargs))
        return True

    def set_entity_pose(self, **kwargs):
        """Record a pose request and acknowledge it."""
        self.calls.append(('pose', kwargs))
        return True


def _samples():
    return [_measurement(i, (i - 1) * 10_000_000) for i in range(1, 22)]


def _applied_zero_fact(**overrides):
    values = {
        'session_id': 'run-1',
        'config_hash': 'a' * 64,
        'backend_instance_id': 7,
        'episode_generation': 3,
        'reset_epoch': 2,
        'runtime_generation': 4,
        'final_publisher_instance_id': 11,
        'final_publish_sequence': 8,
        'source': 4,
        'source_instance_id': 12,
        'source_sequence': 2,
        'step_index': 0,
        'transition_id': '',
        'twist': (0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        'barrier_stamp_ns': 100_000_000,
        'receipt_stamp_ns': 110_000_000,
        'applied_receipt_valid': True,
        'applied_final_publisher_instance_id': 11,
        'applied_final_publish_sequence': 8,
        'applied_physics_iteration': 12,
        'applied_sim_stamp_ns': 120_000_000,
        'local_zero_override': False,
        'receive_steady_ns': 0,
    }
    values.update(overrides)
    return AppliedZeroReceiptFact(**values)


def test_reset_requires_actual_zero_and_measured_3d_standstill():
    """Reset needs a selected zero receipt and measured 3D standstill."""
    services = Services()
    now = [0.0]
    adapter = LocalTrainingResetAdapter(
        services, lambda pause, timeout: True,
        lambda: [_measurement(i, i * 10_000_000) for i in range(30, 51)],
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: now[0],
    )
    with pytest.raises(ValueError, match='applied zero receipt'):
        adapter.execute(
            target=ResetTarget(0, 0, 0.1, 0), measured_standstill=_samples(),
            applied_zero_receipt=True,
            reset_emulator_and_buffers=lambda: None,
        )
    with pytest.raises(ValueError, match='21'):
        LocalTrainingResetAdapter.validate_standstill_window(_samples()[:20])


def test_set_pose_ack_is_followed_by_measurement_and_exact_model_name():
    """Pose acknowledgment is followed by measurement of the named model."""
    services = Services()
    reset = []
    adapter = LocalTrainingResetAdapter(
        services, lambda pause, timeout: True,
        lambda: [_measurement(i, i * 10_000_000) for i in range(30, 51)],
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: 0.0,
    )
    facts = adapter.execute(
        target=ResetTarget(0, 0, 0.1, 0), measured_standstill=_samples(),
        applied_zero_receipt=_applied_zero_fact(),
        reset_emulator_and_buffers=lambda: reset.append(True),
    )
    assert facts.set_pose_acknowledged and facts.measured_target_valid
    assert reset == [True]
    pose_call = next(
        kwargs for kind, kwargs in services.calls if kind == 'pose'
    )
    assert pose_call['world_name'] == 'b2_training_arena'
    assert pose_call['entity_name'] == 'mecanum_b2'


def test_invalid_post_ack_measurement_fails_closed():
    """Invalid post-ack pose measurements fail closed."""
    adapter = LocalTrainingResetAdapter(
        Services(), lambda pause, timeout: True,
        lambda: [ResetMeasurement(
            i, i * 10_000_000, 0.1, 0, 0.1, 0, 0, 0,
            (0, 0, 0), (0, 0, 0), True, False, True,
            'run-1', 'a' * 64, 7, 2, 0, 3, 4,
        ) for i in range(30, 51)],
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: 0.0,
    )
    with pytest.raises(ValueError, match='XY'):
        adapter.execute(
            target=ResetTarget(0, 0, 0.1, 0), measured_standstill=_samples(),
            applied_zero_receipt=_applied_zero_fact(),
            reset_emulator_and_buffers=lambda: None,
        )


@pytest.mark.parametrize(
    'sample, match',
    [
        (
            replace(_measurement(1, 0), runtime_generation=5),
            'identity mismatch',
        ),
        (
            replace(_measurement(1, 0), receive_steady_ns=-1),
            'receive steady',
        ),
        (
            replace(_measurement(1, 0), linear_xyz_mps=(0.02, 0, 0)),
            'linear standstill limit',
        ),
        (
            replace(_measurement(1, 0), angular_xyz_radps=(0, 0, 0.03)),
            'angular standstill limit',
        ),
        (
            replace(_measurement(1, 0), linear_xyz_mps=(0, 0, float('inf'))),
            'complete and finite',
        ),
    ],
)
def test_reset_rejects_stale_identity_or_invalid_standstill(sample, match):
    """Standstill facts must be fresh, identity-bound and within 3D limits."""
    samples = _samples()
    samples[0] = sample
    with pytest.raises(ValueError, match=match):
        if match in {'identity mismatch', 'receive steady'}:
            adapter = LocalTrainingResetAdapter(
                Services(), lambda pause, timeout: True,
                lambda: _samples(), expected_session_id='run-1',
                expected_config_hash='a' * 64,
                expected_backend_instance_id=7, expected_reset_epoch=2,
                expected_episode_generation=3,
                expected_runtime_generation=4,
                expected_final_publisher_instance_id=11,
                expected_safe_stop_source_instance_id=12,
                expected_barrier_stamp_ns=100_000_000,
                sleep=lambda _: None, monotonic=lambda: 0.0,
            )
            adapter._validate_identity_and_freshness(
                [sample], after_steady_s=-5.0,
            )
        else:
            LocalTrainingResetAdapter.validate_standstill_window(samples)


def test_reset_freshness_failure_reports_exact_age_without_relaxing_limit():
    sample = replace(
        _measurement(11, 550_000_000),
        receive_steady_ns=700_000_000,
    )
    adapter = LocalTrainingResetAdapter(
        Services(), lambda pause, timeout: True,
        lambda: [sample], expected_session_id='run-1',
        expected_config_hash='a' * 64, expected_backend_instance_id=7,
        expected_reset_epoch=2, expected_episode_generation=3,
        expected_runtime_generation=4, expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: 1.0,
    )
    with pytest.raises(ValueError) as error:
        adapter._validate_identity_and_freshness([sample], after_steady_s=0.5)
    assert str(error.value) == (
        'reset measurement exceeds receive freshness: iteration=11, '
        'stamp_ns=550000000, receive_steady_ns=700000000, '
        'now_steady_ns=1000000000, receive_age_ns=300000000, '
        'max_receive_age_ns=200000000'
    )


def test_reset_rejects_large_twist_after_successful_pose_ack():
    """Pose ACK cannot substitute for measured post-resume standstill."""
    post = [
        replace(
            _measurement(i, i * 10_000_000),
            linear_xyz_mps=(0.02, 0.0, 0.0),
        )
        for i in range(30, 51)
    ]
    adapter = LocalTrainingResetAdapter(
        Services(), lambda pause, timeout: True, lambda: post,
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: 0.0,
    )
    with pytest.raises(ValueError, match='linear standstill limit'):
        adapter.execute(
            target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=_samples(),
            applied_zero_receipt=_applied_zero_fact(),
            reset_emulator_and_buffers=lambda: None,
        )


@pytest.mark.parametrize(
    'case, match, services_called',
    [
        ('missing_pre', '21 measured 100 Hz samples', 0),
        ('wrong_backend', 'identity mismatch', 0),
        ('iteration_gap', 'missing physics iteration', 0),
        ('non_finite', 'complete and finite', 0),
        ('post_missing', '21 measured 100 Hz samples', 3),
        ('stale_steady', 'receive freshness', 3),
        ('future_steady', 'stale or future', 3),
        ('stale_ros', 'not newer than reset barrier', 3),
    ],
)
def test_execute_rejects_invalid_measurement_at_owned_boundary(
    case, match, services_called,
):
    """Reject bad measured facts through the full reset adapter entrypoint."""
    services = Services()
    now = [0.0]
    pre = _samples()
    post = [
        replace(
            _measurement(i, i * 10_000_000), receive_steady_ns=0,
        )
        for i in range(30, 51)
    ]
    if case == 'missing_pre':
        pre = []
    elif case == 'wrong_backend':
        pre[0] = replace(pre[0], backend_instance_id=8)
    elif case == 'iteration_gap':
        pre[10] = replace(pre[10], iteration=99)
    elif case == 'non_finite':
        pre[0] = replace(
            pre[0], angular_xyz_radps=(0.0, float('nan'), 0.0),
        )
    elif case in {'stale_steady', 'future_steady', 'stale_ros'}:
        if case == 'future_steady':
            post = [
                replace(sample, receive_steady_ns=600_000_000)
                for sample in post
            ]
        elif case == 'stale_ros':
            post = [
                replace(
                    sample,
                    stamp_ns=(sample.iteration - 30) * 10_000_000,
                    receive_steady_ns=500_000_000,
                )
                for sample in post
            ]
    elif case == 'post_missing':
        post = []

    def confirm_state(pause, timeout):
        if not pause:
            now[0] = 500_000_000 / 1_000_000_000
        return True

    adapter = LocalTrainingResetAdapter(
        services, confirm_state, lambda: post,
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: now[0],
    )
    with pytest.raises(ValueError, match=match):
        adapter.execute(
            target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=pre,
            applied_zero_receipt=_applied_zero_fact(),
            reset_emulator_and_buffers=lambda: None,
        )
    assert len(services.calls) == services_called
    assert not any(kind == 'pose' for kind, _ in services.calls) or (
        case in {
            'post_missing', 'stale_steady', 'future_steady', 'stale_ros',
        }
    )


def test_reset_total_deadline_is_checked_before_next_service_request():
    """An exhausted total deadline prevents issuing the next reset service."""
    services = Services()
    now = [0.0]

    def confirm_pause(pause, timeout):
        now[0] = 16.0
        return True

    adapter = LocalTrainingResetAdapter(
        services, confirm_pause, lambda: _samples(),
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: now[0],
    )
    with pytest.raises(TimeoutError, match='total reset deadline'):
        adapter.execute(
            target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=_samples(),
            applied_zero_receipt=_applied_zero_fact(),
            reset_emulator_and_buffers=lambda: None,
        )
    assert [kind for kind, _ in services.calls] == ['control']


def test_yaw_target_comparison_wraps_across_pi_boundary():
    """Yaw error uses shortest wrapped angular distance."""
    measurement = replace(_measurement(1, 0), yaw_rad=3.135)
    LocalTrainingResetAdapter.validate_target(
        measurement, ResetTarget(0, 0, 0.1, -3.135),
    )


def test_ros_service_adapter_uses_jazzy_endpoints_and_exact_model_name():
    """Gazebo service adapters use the bound endpoints and model name."""
    from ros_gz_interfaces.srv import ControlWorld, SetEntityPose

    class Future:
        """Return an immediately completed fake service response."""

        def __init__(self, response):
            """Store the fake service response."""
            self._response = response

        def done(self):
            """Report the fake operation as complete."""
            return True

        def result(self):
            """Return the stored response."""
            return self._response

    class Client:
        """Capture service client creation and request data."""

        def __init__(self, service_type, endpoint):
            """Store client identity and an empty request slot."""
            self.service_type = service_type
            self.endpoint = endpoint
            self.request = None

        def wait_for_service(self, timeout_sec):
            """Acknowledge only the test's one second timeout."""
            return timeout_sec == 1.0

        def call_async(self, request):
            """Capture a request and return an immediate fake future."""
            self.request = request
            return Future(self.service_type.Response(success=True))

    class Node:
        """Create and record fake service clients."""

        def __init__(self):
            """Initialize the client list."""
            self.clients = []

        def create_client(self, service_type, endpoint):
            """Create a fake client for the requested endpoint."""
            client = Client(service_type, endpoint)
            self.clients.append(client)
            return client

    node = Node()
    spin_calls = []
    services = RosGazeboResetServices(
        node, lambda passed_node, future, timeout_sec: spin_calls.append(
            (passed_node, timeout_sec),
        ), monotonic=lambda: 0.0,
    )
    assert services.control_world(
        world_name='b2_training_arena', pause=True, timeout_s=1.0,
    )
    assert services.set_entity_pose(
        world_name='b2_training_arena', entity_name='mecanum_b2',
        target=ResetTarget(0, 0, 0.1, 0.4), timeout_s=1.0,
    )
    assert [client.endpoint for client in node.clients] == [
        '/world/b2_training_arena/control',
        '/world/b2_training_arena/set_pose',
    ]
    assert node.clients[0].service_type is ControlWorld
    assert node.clients[0].request.world_control.pause is True
    assert node.clients[1].service_type is SetEntityPose
    assert node.clients[1].request.entity.name == 'mecanum_b2'
    assert node.clients[1].request.entity.id == 0
    assert node.clients[1].request.pose.orientation.z == pytest.approx(
        0.19866933079506122,
    )
    assert len(spin_calls) == 2 and all(
        item[0] is node and item[1] == 1.0 for item in spin_calls
    )


def test_late_service_future_cannot_turn_timed_out_reset_into_success():
    """A late response cannot change the adapter's bounded failure result."""
    from ros_gz_interfaces.srv import ControlWorld, SetEntityPose

    class Future:
        """Represent an incomplete future that completes after timeout."""

        def __init__(self):
            """Start without a response."""
            self.response = None

        def done(self):
            """Expose completion only after the test explicitly delivers it."""
            return self.response is not None

        def result(self):
            """Return the late response after delivery."""
            return self.response

    class Client:
        """Return one pending future from the production adapter call."""

        def __init__(self):
            """Create the pending future slot."""
            self.future = Future()

        def wait_for_service(self, timeout_sec):
            """Report discovery within the injected deadline."""
            return timeout_sec == 1.0

        def call_async(self, request):
            """Capture the request and return the pending future."""
            self.request = request
            return self.future

    class Node:
        """Provide fake clients at the ROS node boundary."""

        def __init__(self):
            """Create fake service clients and record their endpoints."""
            self.client = Client()
            self.endpoints = []

        def create_client(self, service_type, endpoint):
            """Return the client and validate the Jazzy service mapping."""
            expected = {
                ControlWorld: '/world/b2_training_arena/control',
                SetEntityPose: '/world/b2_training_arena/set_pose',
            }
            assert endpoint == expected[service_type]
            self.endpoints.append(endpoint)
            return self.client

    node = Node()
    adapter = RosGazeboResetServices(
        node, lambda passed_node, future, timeout_sec: None,
        monotonic=lambda: 0.0,
    )
    assert node.endpoints == [
        '/world/b2_training_arena/control',
        '/world/b2_training_arena/set_pose',
    ]
    result = adapter.control_world(
        world_name='b2_training_arena', pause=True, timeout_s=1.0,
    )
    assert result is False
    assert not node.client.future.done()

    node.client.future.response = ControlWorld.Response(success=True)

    assert node.client.future.done()
    assert node.client.future.result().success is True
    assert result is False


@pytest.mark.parametrize(
    'override, match',
    [
        ({'session_id': 'wrong'}, 'identity mismatch'),
        ({'backend_instance_id': 8}, 'identity mismatch'),
        ({'episode_generation': 9}, 'identity mismatch'),
        ({'runtime_generation': 9}, 'identity mismatch'),
        ({'source_instance_id': 13}, 'bound SAFE_STOP'),
        ({'final_publish_sequence': 9}, 'selected zero receipt key'),
        (
            {'applied_final_publisher_instance_id': 13},
            'selected zero receipt key',
        ),
        ({'local_zero_override': True}, 'selected zero receipt key'),
        ({'applied_receipt_valid': False}, 'selected zero receipt key'),
        ({'source': 1}, 'bound SAFE_STOP'),
        ({'step_index': 1}, 'bound SAFE_STOP'),
        ({'twist': (0.0, 0.0, float('nan'), 0.0, 0.0, 0.0)}, 'finite zero'),
        ({'barrier_stamp_ns': 110_000_000}, 'timing/barrier'),
        ({'receive_steady_ns': -1}, 'stale or future'),
    ],
)
def test_reset_rejects_unbound_or_invalid_selected_zero_facts(override, match):
    """Reject zero receipt facts missing the required bindings."""
    adapter = LocalTrainingResetAdapter(
        Services(), lambda pause, timeout: True, lambda: _samples(),
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        sleep=lambda _: None, monotonic=lambda: 0.0,
    )
    fact = _applied_zero_fact(**override)
    with pytest.raises(ValueError, match=match):
        adapter.execute(
            target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=_samples(),
            applied_zero_receipt=fact,
            reset_emulator_and_buffers=lambda: None,
        )


class ResetStreamClock:
    """Clock giả chỉ tiến khi nguồn phát mẫu hoặc phép pause chủ động tiến."""

    def __init__(self):
        self.ns = 1_000_000_000
        self.ros_ns = 300_000_000

    def now(self):
        return self.ns / 1_000_000_000

    def sleep(self, duration):
        self.ns += round(duration * 1_000_000_000)

    def stream(self, first_iteration, first_stamp, mutation=None):
        for index in range(21):
            self.ns += 10_000_000
            self.ros_ns = first_stamp + index * 10_000_000
            sample = replace(_measurement(first_iteration + index, self.ros_ns),
                             receive_steady_ns=self.ns,
                             oracle_receive_steady_ns=self.ns,
                             oracle_stamp_ns=self.ros_ns)
            if mutation is not None:
                sample = mutation(sample, index)
            yield sample

    def zero(self):
        return _applied_zero_fact(receive_steady_ns=self.ns,
                                  receipt_stamp_ns=self.ros_ns,
                                  applied_sim_stamp_ns=self.ros_ns)


def stream_reset_adapter(clock, services, pause_calls):
    return LocalTrainingResetAdapter(
        services, lambda paused, timeout: True,
        lambda: clock.stream(50, clock.ros_ns + 10_000_000),
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11,
        expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000,
        monotonic=clock.now, sleep=clock.sleep,
        oracle_max_age_ns=100_000_000, now_ros_ns=lambda: clock.ros_ns,
        native_pause=lambda fact, timeout: pause_calls.append((fact, timeout)) or True,
    )


def test_d03_live_rtf1_checks_each_join_then_last_and_uses_native_pause():
    clock = ResetStreamClock()
    services, pauses = Services(), []
    adapter = stream_reset_adapter(clock, services, pauses)
    result = adapter.execute(
        target=ResetTarget(0, 0, 0.1, 0),
        measured_standstill=clock.stream(1, 300_000_000),
        applied_zero_receipt=clock.zero,
        reset_emulator_and_buffers=lambda: None,
        reset_deadline=clock.now() + 15, paused_hold_s=0.25,
    )
    assert len(pauses) == 1
    assert pauses[0][0].receive_steady_ns == 1_210_000_000
    assert 0 < pauses[0][1] <= 1
    assert result.measurement.iteration == 70
    assert clock.ns == 1_670_000_000
    assert [kind for kind, _ in services.calls] == ['pose', 'control']
    assert services.calls[-1][1]['pause'] is False


@pytest.mark.parametrize('mutation, expected', [
    (lambda s, i: replace(s, oracle_receive_steady_ns=s.oracle_receive_steady_ns - 100_000_001), 'oracle pair'),
    (lambda s, i: replace(s, oracle_stamp_ns=s.stamp_ns + 1), 'oracle pair'),
    (lambda s, i: replace(s, receive_steady_ns=s.receive_steady_ns - 200_000_001), 'receive freshness'),
    (lambda s, i: replace(s, iteration=s.iteration + (1 if i == 10 else 0)), 'missing physics iteration'),
])
def test_d03_stale_or_mismatched_pair_and_missing_iteration_reject_before_pause(mutation, expected):
    clock = ResetStreamClock()
    services, pauses = Services(), []
    adapter = stream_reset_adapter(clock, services, pauses)
    with pytest.raises(ValueError, match=expected):
        adapter.execute(target=ResetTarget(0, 0, 0.1, 0),
                        measured_standstill=clock.stream(1, 300_000_000, mutation),
                        applied_zero_receipt=clock.zero,
                        reset_emulator_and_buffers=lambda: None)
    assert not services.calls and not pauses


def test_d03_rechecks_final_sample_after_fresh_w1_acquisition():
    clock = ResetStreamClock()
    services, pauses = Services(), []
    adapter = stream_reset_adapter(clock, services, pauses)

    def delayed_zero():
        clock.ns += 101_000_000
        clock.ros_ns += 101_000_000
        return clock.zero()

    with pytest.raises(ValueError, match='oracle pair'):
        adapter.execute(target=ResetTarget(0, 0, 0.1, 0),
                        measured_standstill=clock.stream(1, 300_000_000),
                        applied_zero_receipt=delayed_zero,
                        reset_emulator_and_buffers=lambda: None)
    assert not services.calls and not pauses


def test_d03_zero_proof_cannot_age_through_standstill_collection():
    clock = ResetStreamClock()
    services, pauses = Services(), []
    adapter = stream_reset_adapter(clock, services, pauses)
    with pytest.raises(ValueError, match='zero receipt proof is stale'):
        adapter.execute(target=ResetTarget(0, 0, 0.1, 0),
                        measured_standstill=clock.stream(1, 300_000_000),
                        applied_zero_receipt=clock.zero(),
                        reset_emulator_and_buffers=lambda: None)
    assert not services.calls and not pauses


def test_d03_shared_reset_deadline_is_not_restarted_by_adapter():
    clock = ResetStreamClock()
    services, pauses = Services(), []
    adapter = stream_reset_adapter(clock, services, pauses)
    with pytest.raises(TimeoutError, match='total reset deadline'):
        adapter.execute(target=ResetTarget(0, 0, 0.1, 0),
                        measured_standstill=clock.stream(1, 300_000_000),
                        applied_zero_receipt=clock.zero,
                        reset_emulator_and_buffers=lambda: None,
                        reset_deadline=clock.now() + 0.15)
    assert not services.calls and not pauses


def test_d03_future_application_fact_rejects_before_native_pause():
    clock = ResetStreamClock()
    services, pauses = Services(), []
    adapter = stream_reset_adapter(clock, services, pauses)
    def future_zero():
        return replace(clock.zero(), applied_sim_stamp_ns=clock.ros_ns + 1)
    with pytest.raises(ValueError, match='application stamp is future'):
        adapter.execute(target=ResetTarget(0, 0, 0.1, 0),
                        measured_standstill=clock.stream(1, 300_000_000),
                        applied_zero_receipt=future_zero,
                        reset_emulator_and_buffers=lambda: None)
    assert not services.calls and not pauses


def async_reset_fixture(clock, services, pauses, *, native_delay_s=0., mutation=None):
    import asyncio
    async def samples(first_iteration, first_stamp):
        for sample in clock.stream(first_iteration, first_stamp, mutation):
            await asyncio.sleep(0)
            yield sample
    async def native_pause(fact, timeout):
        pauses.append((fact, timeout))
        clock.ns += round(native_delay_s * 1e9)
        await asyncio.sleep(0)
        return True
    async def sleep(seconds):
        clock.sleep(seconds)
        await asyncio.sleep(0)
    adapter = LocalTrainingResetAdapter(services, lambda paused, timeout: True,
        lambda: samples(50, clock.ros_ns + 10_000_000),
        expected_session_id='run-1', expected_config_hash='a' * 64,
        expected_backend_instance_id=7, expected_reset_epoch=2,
        expected_episode_generation=3, expected_runtime_generation=4,
        expected_final_publisher_instance_id=11, expected_safe_stop_source_instance_id=12,
        expected_barrier_stamp_ns=100_000_000, monotonic=clock.now, sleep=sleep,
        oracle_max_age_ns=100_000_000, now_ros_ns=lambda: clock.ros_ns, native_pause=native_pause)
    return adapter, samples


def test_async_reset_runs_same_d03_validators_and_only_native_pauses():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses)
    result = asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
        measured_standstill=samples(1, 300_000_000), applied_zero_receipt=clock.zero,
        reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15,
        paused_hold_s=0.25))
    assert len(pauses) == 1 and result.measurement.iteration == 70
    assert result.measurement.oracle_stamp_ns == result.measurement.stamp_ns
    assert clock.ns == 1_670_000_000
    assert [name for name, _ in services.calls] == ['pose', 'control']
    assert services.calls[-1][1]['pause'] is False


def test_production_reset_handoff_runs_real_adapter_and_restores_interval():
    import asyncio
    import sys
    from mecanum_nav_rl.runtime_simulation.b23_runner import execute_reset_with_bounded_thread_handoff
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses)
    original = sys.getswitchinterval()
    observed = []
    async def measured():
        async for sample in samples(1, 300_000_000):
            observed.append(sys.getswitchinterval())
            yield sample
    result = asyncio.run(execute_reset_with_bounded_thread_handoff(adapter,
        target=ResetTarget(0, 0, 0.1, 0), measured_standstill=measured(),
        applied_zero_receipt=clock.zero, reset_emulator_and_buffers=lambda:None,
        reset_deadline=clock.now()+15, paused_hold_s=.25))
    assert observed and all(value == .001 for value in observed)
    assert result.measurement.iteration == 70 and len(pauses) == 1
    assert sys.getswitchinterval() == original


def test_async_reset_keeps_standstill_tail_fresh_during_delayed_w1():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    tail_ready = asyncio.Event()

    async def measured_samples():
        for sample in clock.stream(1, 300_000_000):
            await asyncio.sleep(0)
            yield sample
        for sample in clock.stream(22, 510_000_000):
            await asyncio.sleep(0)
            yield sample
            if sample.iteration == 42:
                tail_ready.set()

    async def delayed_zero():
        await tail_ready.wait()
        await asyncio.sleep(0)
        return _applied_zero_fact(receive_steady_ns=clock.ns,
            receipt_stamp_ns=clock.ros_ns, applied_sim_stamp_ns=clock.ros_ns,
            applied_physics_iteration=42)

    result = asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
        measured_standstill=measured_samples(), applied_zero_receipt=delayed_zero,
        reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15))

    assert len(pauses) == 1
    assert pauses[0][0].applied_physics_iteration == 42
    assert result.applied_zero_receipt.applied_sim_stamp_ns == 710_000_000
    assert result.measurement.iteration == 70


def test_async_reset_late_true_ack_does_not_reopen_expired_phase():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses, native_delay_s=1.001)
    with pytest.raises(TimeoutError, match='pause service'):
        asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=samples(1, 300_000_000), applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15))
    assert len(pauses) == 1 and not services.calls


@pytest.mark.parametrize('mutation', [
    lambda sample, i: replace(sample, oracle_stamp_ns=sample.stamp_ns + 1),
    lambda sample, i: replace(sample, oracle_receive_steady_ns=sample.oracle_receive_steady_ns - 100_000_001),
    lambda sample, i: replace(sample, iteration=sample.iteration + int(i == 10)),
])
def test_async_reset_bad_source_data_never_reaches_native_pause(mutation):
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses, mutation=mutation)
    with pytest.raises(ValueError):
        asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=samples(1, 300_000_000), applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15))
    assert not pauses and not services.calls


def test_async_reset_shared_deadline_is_not_restarted():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses)
    with pytest.raises(TimeoutError):
        asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=samples(1, 300_000_000), applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 0.15))
    assert not pauses and not services.calls


def test_async_reset_cannot_use_coordinator_pause_fallback():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses)
    adapter._native_pause = None  # Biên I/O chưa được nối phải fail trước action.
    with pytest.raises(ValueError, match='native pause'):
        asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
            measured_standstill=samples(1, 300_000_000), applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15))
    assert not services.calls


def test_async_reset_braking_samples_do_not_relabel_or_refresh_standstill_window():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    async def braking_then_still():
        for sample in clock.stream(1, 300_000_000):
            if sample.iteration <= 5:
                sample = replace(sample, linear_xyz_mps=(0.02, 0., 0.))
            yield sample
        for sample in clock.stream(22, 510_000_000):
            yield sample
    result = asyncio.run(adapter.execute_async(target=ResetTarget(0, 0, 0.1, 0),
        measured_standstill=braking_then_still(), applied_zero_receipt=clock.zero,
        reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15,
        paused_hold_s=0.25))
    assert len(pauses) == 1
    assert pauses[0][0].receipt_stamp_ns == 550_000_000
    assert result.measurement.iteration == 70 and clock.ns == 1_720_000_000


def test_async_braking_cannot_use_five_steady_seconds_to_exceed_two_ros_seconds():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    async def late_still():
        for block in range(11):
            for sample in clock.stream(1+21*block, 300_000_000+210_000_000*block):
                yield replace(sample, linear_xyz_mps=(.02,0.,0.)) if sample.iteration <= 210 else sample
    with pytest.raises(TimeoutError, match='braking.*2 s ROS'):
        asyncio.run(adapter.execute_async(target=ResetTarget(0,0,.1,0),
            measured_standstill=late_still(), applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda:None, reset_deadline=clock.now()+15))
    assert not pauses and not services.calls


def test_async_stop_window_is_not_renewed_after_w0_and_lifecycle_work():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses)
    deadline = clock.now()+.15  # 4,85 s stop budget đã dùng trước khi vào adapter.
    with pytest.raises(TimeoutError):
        asyncio.run(adapter.execute_async(target=ResetTarget(0,0,.1,0),
            measured_standstill=samples(1,300_000_000),applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda:None,reset_deadline=clock.now()+15,stop_deadline=deadline))
    assert not pauses and not services.calls and clock.now() <= deadline


def test_async_braking_origin_uses_original_w0_source_time():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, samples = async_reset_fixture(clock, services, pauses)
    with pytest.raises(TimeoutError, match='braking.*2 s ROS'):
        asyncio.run(adapter.execute_async(target=ResetTarget(0,0,.1,0),
            measured_standstill=samples(1,2_500_000_000),applied_zero_receipt=clock.zero,
            reset_emulator_and_buffers=lambda:None,reset_deadline=clock.now()+15,
            braking_start_stamp_ns=300_000_000))
    assert not pauses and not services.calls


def test_measurement_validator_trace_records_success_and_preserves_failure():
    adapter = object.__new__(LocalTrainingResetAdapter)
    records = []
    adapter._validation_trace = lambda sample, start, end, ok: records.append(
        (sample.iteration, sample.stamp_ns, start, end, ok))
    adapter._validate_identity_and_freshness = lambda *_args, **_kwargs: None
    sample = _measurement(7, 90)
    adapter._validate_async_sample_traced(sample, after_steady_s=0)
    bad = replace(sample, linear_xyz_mps=(0,))
    with pytest.raises(ValueError, match='shape/iteration'):
        adapter._validate_async_sample_traced(bad, after_steady_s=0)
    assert [(r[0], r[1], r[4]) for r in records] == [(7, 90, True), (7, 90, False)]
    assert all(r[2] <= r[3] for r in records)
    adapter._validation_trace = lambda *_args: (_ for _ in ()).throw(RuntimeError('trace failed'))
    with pytest.raises(ValueError, match='shape/iteration'):
        adapter._validate_async_sample_traced(bad, after_steady_s=0)


@pytest.mark.parametrize('batch', [1, 2])
@pytest.mark.parametrize('w1_failure', ['error', 'timeout', 'invalid_result'])
def test_async_reset_surfaces_monitor_failure_before_pending_w1_error(w1_failure, batch):
    """Giữ lỗi tail đầu tiên và chờ W1 kết thúc trong deadline gốc."""
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    adapter._monitor_yield_batch = batch
    async def exercise():
        w1_started, invalid_sent, w1_finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def measured():
            for sample in clock.stream(1, 300_000_000):
                await asyncio.sleep(0)
                yield sample
            await w1_started.wait()
            sample = next(clock.stream(22, 510_000_000))
            invalid_sent.set()
            yield replace(sample, receive_steady_ns=clock.ns-200_000_001)
        async def delayed_zero():
            w1_started.set()
            try:
                await invalid_sent.wait()
                if w1_failure == 'timeout':
                    await asyncio.Event().wait()
                await asyncio.sleep(.03)
                if w1_failure == 'invalid_result':
                    return None
                raise RuntimeError('later native fault flags=4')
            finally:
                w1_finished.set()
        with pytest.raises(ValueError, match='receive freshness') as failure:
            await asyncio.wait_for(adapter.execute_async(
                target=ResetTarget(0,0,.1,0), measured_standstill=measured(),
                applied_zero_receipt=delayed_zero, reset_emulator_and_buffers=lambda:None,
                reset_deadline=clock.now()+15, stop_deadline=clock.now()+.26), timeout=.2)
        assert w1_finished.is_set()
        if w1_failure != 'invalid_result':
            expected = 'later native fault flags=4' if w1_failure == 'error' else 'TimeoutError'
            assert any(expected in note for note in failure.value.__notes__)
            seen = set()
            current = failure.value
            while current is not None and id(current) not in seen:
                seen.add(id(current))
                assert 'later native fault flags=4' not in str(current)
                assert not isinstance(current, asyncio.TimeoutError)
                current = current.__cause__ or current.__context__
    asyncio.run(exercise())
    assert not services.calls and not pauses


def test_async_reset_first_w1_error_wins_over_monitor_error_same_turn(monkeypatch):
    """Hai lỗi gần nhau giữ thứ tự ghi nhận ở callback thực thi trước."""
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    async def exercise():
        release_monitor = asyncio.Event()
        monitor_failed = asyncio.Event()
        original_await = LocalTrainingResetAdapter._await_bounded

        def trace(sample, start, end, success):
            if not success:
                monitor_failed.set()

        adapter._validation_trace = trace

        async def gated_await(self, invoke, **kwargs):
            try:
                return await original_await(self, invoke, **kwargs)
            except RuntimeError:
                if kwargs['phase'] == 'W1 acquisition':
                    await asyncio.wait_for(monitor_failed.wait(), timeout=.1)
                raise

        monkeypatch.setattr(LocalTrainingResetAdapter, '_await_bounded', gated_await)

        async def measured():
            for sample in clock.stream(1, 300_000_000):
                await asyncio.sleep(0)
                yield sample
            await release_monitor.wait()
            sample = next(clock.stream(22, 510_000_000))
            yield replace(sample, receive_steady_ns=clock.ns-200_000_001)

        async def w1():
            release_monitor.set()
            raise RuntimeError('first W1 failure')

        with pytest.raises(RuntimeError, match='first W1 failure'):
            await adapter.execute_async(
                target=ResetTarget(0, 0, .1, 0), measured_standstill=measured(),
                applied_zero_receipt=w1, reset_emulator_and_buffers=lambda: None,
                reset_deadline=clock.now()+15)
        assert monitor_failed.is_set()

    asyncio.run(exercise())
    assert not services.calls and not pauses


@pytest.mark.parametrize('batch', [1, 2])
@pytest.mark.parametrize('kind', ['sync', 'async', 'cancel'])
def test_async_reset_w1_first_failure_and_external_cancel(kind, batch):
    """Lỗi W1 quan sát trước và hủy từ ngoài giữ nguyên semantics."""
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    adapter._monitor_yield_batch = batch

    async def exercise():
        entered = asyncio.Event()

        async def measured():
            for sample in clock.stream(1, 300_000_000):
                await asyncio.sleep(0)
                yield sample
            await asyncio.Event().wait()

        def sync_w1():
            raise RuntimeError('first W1 failure')

        async def async_w1():
            entered.set()
            if kind == 'cancel':
                await asyncio.Event().wait()
            raise RuntimeError('first W1 failure')

        task = asyncio.create_task(adapter.execute_async(
            target=ResetTarget(0, 0, .1, 0), measured_standstill=measured(),
            applied_zero_receipt=sync_w1 if kind == 'sync' else async_w1,
            reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now()+15))
        if kind == 'cancel':
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(RuntimeError, match='first W1 failure'):
                await task

    asyncio.run(exercise())
    assert not services.calls and not pauses


@pytest.mark.parametrize('outcome', ['raise', 'return'])
def test_async_reset_sync_w1_invoked_before_monitor_scheduled(outcome):
    """Callback W1 đồng bộ chạy ngay, trước monitor vừa tạo."""
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    order = []

    async def measured():
        for sample in clock.stream(1, 300_000_000):
            await asyncio.sleep(0)
            yield sample
        order.append('monitor')
        await asyncio.Event().wait()

    def w1():
        order.append('w1')
        if outcome == 'raise':
            raise RuntimeError('sync W1')
        return None

    async def exercise():
        with pytest.raises(RuntimeError if outcome == 'raise' else ValueError):
            await adapter.execute_async(
                target=ResetTarget(0, 0, .1, 0), measured_standstill=measured(),
                applied_zero_receipt=w1, reset_emulator_and_buffers=lambda: None,
                reset_deadline=clock.now()+15)

    asyncio.run(exercise())
    assert order[0] == 'w1'


def test_ready_standstill_monitor_yields_to_already_runnable_pump():
    """Mẫu ready liên tục không được giữ event loop khi pump đã runnable."""
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    yielded, observed = [], []

    async def ready_samples():
        for first, stamp in ((1, 300_000_000), (22, 510_000_000), (43, 720_000_000)):
            for sample in clock.stream(first, stamp):
                yielded.append(sample.iteration)
                yield sample

    async def exercise():
        pump_ran = asyncio.Event()
        async def w1():
            observed.append(('w1', len(yielded)))
            async def pump():
                observed.append(('pump', len(yielded)))
                pump_ran.set()
            asyncio.create_task(pump())
            await pump_ran.wait()
            raise RuntimeError('pump observed')
        with pytest.raises(RuntimeError, match='pump observed'):
            await adapter.execute_async(target=ResetTarget(0, 0, .1, 0),
                measured_standstill=ready_samples(), applied_zero_receipt=w1,
                reset_emulator_and_buffers=lambda:None, reset_deadline=clock.now()+15)
        assert observed[0][0] == 'w1' and observed[1][0] == 'pump'
        assert observed[1][1] - observed[0][1] <= 1
    asyncio.run(exercise())


@pytest.mark.parametrize('moving_first', [False, True])
def test_collect_ready_measurements_yields_to_runnable_pump(moving_first):
    """Collection và nhánh braking phải cho pump chạy khi iterator luôn ready."""
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    yielded, observed = [], []
    async def source():
        for first, stamp in ((1, 300_000_000), (22, 510_000_000)):
            for sample in clock.stream(first, stamp):
                yielded.append(sample.iteration)
                if moving_first and sample.iteration == 1:
                    sample = replace(sample, linear_xyz_mps=(.02, 0., 0.))
                yield sample
    async def exercise():
        async def pump(): observed.append(len(yielded))
        task = asyncio.create_task(pump())
        samples = await adapter._collect_window_async(source(),
            deadline=clock.now()+5., after_steady_s=0, enforce_braking=True)
        await task
        assert len(samples) == 21
        assert observed[0] <= 1
    asyncio.run(exercise())


def test_r01a_monitor_batches_two_ready_samples_but_runs_waiting_pump():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    adapter._monitor_yield_batch = 2
    yielded, observed = [], []
    async def samples():
        for first, stamp in ((1, 300_000_000), (22, 510_000_000), (43, 720_000_000)):
            for sample in clock.stream(first, stamp):
                yielded.append(sample.iteration)
                yield sample
    async def exercise():
        async def w1():
            start = len(yielded)
            async def pump():
                observed.append(len(yielded) - start)
            task = asyncio.create_task(pump())
            await task
            raise RuntimeError('pump ran')
        with pytest.raises(RuntimeError, match='pump ran'):
            await adapter.execute_async(target=ResetTarget(0, 0, .1, 0),
                measured_standstill=samples(), applied_zero_receipt=w1,
                reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now()+15)
    asyncio.run(exercise())
    assert observed == [2]


@pytest.mark.parametrize('fault, message', [('stale', 'receive freshness'),
                                             ('gap', 'missing physics iteration')])
def test_r01a_batched_monitor_rejects_each_invalid_sample(fault, message):
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    adapter._monitor_yield_batch = 2
    async def exercise():
        seen = asyncio.Event()
        async def samples():
            for sample in clock.stream(1, 300_000_000):
                yield sample
            sample = next(clock.stream(22, 510_000_000))
            seen.set()
            if fault == 'stale':
                sample = replace(sample, receive_steady_ns=clock.ns - 200_000_001)
            else:
                sample = replace(sample, iteration=23)
            yield sample
        async def w1():
            await seen.wait()
            await asyncio.sleep(0)
            raise RuntimeError('later W1')
        with pytest.raises(ValueError, match=message):
            await adapter.execute_async(target=ResetTarget(0, 0, .1, 0),
                measured_standstill=samples(), applied_zero_receipt=w1,
                reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now()+15)
    asyncio.run(exercise())
    assert not services.calls and not pauses


def test_r01a_batched_monitor_yields_immediately_after_moving():
    import asyncio
    clock, services, pauses = ResetStreamClock(), Services(), []
    adapter, _ = async_reset_fixture(clock, services, pauses)
    adapter._monitor_yield_batch = 2
    yielded, seen = [], []
    async def samples():
        for first, stamp in ((1, 300_000_000), (22, 510_000_000)):
            for sample in clock.stream(first, stamp):
                yielded.append(sample.iteration)
                yield replace(sample, linear_xyz_mps=(.02, 0., 0.)) if sample.iteration == 22 else sample
    async def exercise():
        async def w1():
            start = len(yielded)
            async def pump(): seen.append(len(yielded) - start)
            await asyncio.create_task(pump())
            raise RuntimeError('pump ran')
        with pytest.raises(RuntimeError, match='pump ran'):
            await adapter.execute_async(target=ResetTarget(0, 0, .1, 0),
                measured_standstill=samples(), applied_zero_receipt=w1,
                reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now()+15)
    asyncio.run(exercise())
    assert seen == [1]
