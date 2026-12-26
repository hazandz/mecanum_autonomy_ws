"""B2.2 reset-service adapter that returns measured facts only."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol, Sequence


@dataclass(frozen=True)
class ResetTarget:
    """Provide the requested world-frame reset pose."""

    x_m: float
    y_m: float
    z_m: float
    yaw_rad: float

    def __post_init__(self) -> None:
        """Reject reset targets with invalid numeric values."""
        values = (self.x_m, self.y_m, self.z_m, self.yaw_rad)
        if any(
            type(v) not in (int, float) or not math.isfinite(v)
            for v in values
        ):
            raise ValueError(
                'reset target must be finite and explicitly bound'
            )


@dataclass(frozen=True)
class ResetMeasurement:
    """Carry measured pose, 3D twist and health from one physics step."""

    iteration: int
    stamp_ns: int
    x_m: float
    y_m: float
    z_m: float
    roll_rad: float
    pitch_rad: float
    yaw_rad: float
    linear_xyz_mps: tuple[float, float, float]
    angular_xyz_radps: tuple[float, float, float]
    contact_healthy: bool
    contact_active: bool
    footprint_clear: bool
    session_id: str = ''
    config_hash: str = ''
    backend_instance_id: int = 0
    reset_epoch: int = 0
    receive_steady_ns: int = -1
    episode_generation: int = 0
    runtime_generation: int = 0
    oracle_receive_steady_ns: int = -1
    oracle_stamp_ns: int = -1


@dataclass(frozen=True)
class AppliedZeroReceiptFact:
    """Bind the selected SAFE_STOP receipt to backend application facts."""

    session_id: str
    config_hash: str
    backend_instance_id: int
    episode_generation: int
    reset_epoch: int
    runtime_generation: int
    final_publisher_instance_id: int
    final_publish_sequence: int
    source: int
    source_instance_id: int
    source_sequence: int
    step_index: int
    transition_id: str
    twist: tuple[float, float, float, float, float, float]
    barrier_stamp_ns: int
    receipt_stamp_ns: int
    applied_receipt_valid: bool
    applied_final_publisher_instance_id: int
    applied_final_publish_sequence: int
    applied_physics_iteration: int
    applied_sim_stamp_ns: int
    local_zero_override: bool
    receive_steady_ns: int


@dataclass(frozen=True)
class ResetFacts:
    """Report reset service acknowledgments and validated measurement."""

    pause_confirmed: bool
    set_pose_acknowledged: bool
    resume_confirmed: bool
    measured_target_valid: bool
    measurement: ResetMeasurement
    applied_zero_receipt: AppliedZeroReceiptFact


class GazeboResetServices(Protocol):
    """Define the world-control and entity-pose service boundary."""

    def control_world(
        self, *, world_name: str, pause: bool, timeout_s: float,
    ) -> bool:
        """Request a world pause state with a bounded timeout."""
        ...

    def set_entity_pose(
        self, *, world_name: str, entity_name: str,
        target: ResetTarget, timeout_s: float,
    ) -> bool:
        """Request a named model pose with a bounded timeout."""
        ...


class RosGazeboResetServices:
    """Jazzy service client adapter using an externally owned ROS node."""

    CONTROL_ENDPOINT = '/world/b2_training_arena/control'
    SET_POSE_ENDPOINT = '/world/b2_training_arena/set_pose'

    def __init__(
        self, node: object, spin_until_future_complete: Callable,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Bind the two services to an externally owned ROS node."""
        from ros_gz_interfaces.srv import ControlWorld, SetEntityPose

        self._node = node
        self._spin_until = spin_until_future_complete
        self._monotonic = monotonic
        self._control_type = ControlWorld
        self._set_pose_type = SetEntityPose
        self._control = node.create_client(
            ControlWorld, self.CONTROL_ENDPOINT,
        )
        self._set_pose = node.create_client(
            SetEntityPose, self.SET_POSE_ENDPOINT,
        )

    def control_world(
        self, *, world_name: str, pause: bool, timeout_s: float,
    ) -> bool:
        """Call the exact B2 world-control service."""
        if world_name != LocalTrainingResetAdapter.WORLD:
            raise ValueError('reset service world must be b2_training_arena')
        request = self._control_type.Request()
        request.world_control.pause = pause
        return self._call(self._control, request, timeout_s)

    def set_entity_pose(
        self, *, world_name: str, entity_name: str,
        target: ResetTarget, timeout_s: float,
    ) -> bool:
        """Call set-pose using the exact model name, not a cached ID."""
        if (
            world_name != LocalTrainingResetAdapter.WORLD
            or entity_name != LocalTrainingResetAdapter.ENTITY
        ):
            raise ValueError('SetEntityPose must bind exact MODEL mecanum_b2')
        from ros_gz_interfaces.msg import Entity

        request = self._set_pose_type.Request()
        request.entity.id = 0
        request.entity.name = LocalTrainingResetAdapter.ENTITY
        request.entity.type = Entity.MODEL
        request.pose.position.x = target.x_m
        request.pose.position.y = target.y_m
        request.pose.position.z = target.z_m
        request.pose.orientation.x = 0.0
        request.pose.orientation.y = 0.0
        request.pose.orientation.z = math.sin(target.yaw_rad / 2.0)
        request.pose.orientation.w = math.cos(target.yaw_rad / 2.0)
        return self._call(self._set_pose, request, timeout_s)

    def _call(self, client: object, request: object, timeout_s: float) -> bool:
        if timeout_s <= 0:
            return False
        deadline = self._monotonic() + timeout_s
        if not client.wait_for_service(
            timeout_sec=max(0.0, deadline - self._monotonic()),
        ):
            return False
        remaining = deadline - self._monotonic()
        if remaining <= 0:
            return False
        future = client.call_async(request)
        self._spin_until(self._node, future, timeout_sec=remaining)
        if not future.done():
            return False
        response = future.result()
        return response is not None and bool(response.success)


class LocalTrainingResetAdapter:
    """Run bounded reset services and validate measured reset facts."""

    WORLD = 'b2_training_arena'
    ENTITY = 'mecanum_b2'
    TOTAL_DEADLINE_S = 15.0
    SERVICE_TIMEOUT_S = 1.0
    PAUSE_RESUME_TIMEOUT_S = 2.0
    MEASUREMENT_MAX_RECEIVE_AGE_S = 0.2

    def __init__(
        self, services: GazeboResetServices,
        confirmed_state: Callable[[bool, float], bool],
        measurement: Callable[[], Sequence[ResetMeasurement]],
        *, expected_session_id: str, expected_config_hash: str,
        expected_backend_instance_id: int, expected_reset_epoch: int,
        expected_episode_generation: int, expected_runtime_generation: int,
        expected_final_publisher_instance_id: int,
        expected_safe_stop_source_instance_id: int,
        expected_barrier_stamp_ns: int,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        oracle_max_age_ns: int | None = None,
        now_ros_ns: Callable[[], int] | None = None,
        native_pause: Callable[[AppliedZeroReceiptFact, float], bool] | None = None,
        validation_trace: Callable | None = None,
        monitor_yield_batch: int = 1,
    ) -> None:
        """Inject reset services, confirmed state, measurement and clocks."""
        self._services = services
        self._confirmed_state = confirmed_state
        self._measurement = measurement
        self._expected_session_id = expected_session_id
        self._expected_config_hash = expected_config_hash
        self._expected_backend_instance_id = expected_backend_instance_id
        self._expected_reset_epoch = expected_reset_epoch
        self._expected_episode_generation = expected_episode_generation
        self._expected_runtime_generation = expected_runtime_generation
        self._expected_final_publisher_instance_id = (
            expected_final_publisher_instance_id
        )
        self._expected_safe_stop_source_instance_id = (
            expected_safe_stop_source_instance_id
        )
        self._expected_barrier_stamp_ns = expected_barrier_stamp_ns
        if (
            not expected_session_id
            or len(expected_config_hash) != 64
            or any(c not in '0123456789abcdef' for c in expected_config_hash)
            or type(expected_backend_instance_id) is not int
            or expected_backend_instance_id <= 0
            or type(expected_reset_epoch) is not int
            or expected_reset_epoch < 0
            or type(expected_episode_generation) is not int
            or expected_episode_generation < 0
            or type(expected_runtime_generation) is not int
            or expected_runtime_generation < 0
            or type(expected_final_publisher_instance_id) is not int
            or expected_final_publisher_instance_id <= 0
            or type(expected_safe_stop_source_instance_id) is not int
            or expected_safe_stop_source_instance_id <= 0
            or type(expected_barrier_stamp_ns) is not int
            or expected_barrier_stamp_ns < 0
        ):
            raise ValueError('reset identity binding must be complete')
        self._sleep = sleep
        self._monotonic = monotonic
        if ((native_pause is None) != (oracle_max_age_ns is None)
                or (oracle_max_age_ns is not None and (
                    type(oracle_max_age_ns) is not int or oracle_max_age_ns <= 0
                    or not callable(now_ros_ns) or not callable(native_pause)))):
            raise ValueError('B23 reset requires native pause and explicit oracle freshness budget/clock')
        self._oracle_max_age_ns = oracle_max_age_ns
        self._now_ros_ns = now_ros_ns
        self._native_pause = native_pause
        self._validation_trace = validation_trace
        if type(monitor_yield_batch) is not int or monitor_yield_batch not in (1, 2):
            raise ValueError('monitor yield batch must be 1 or 2')
        self._monitor_yield_batch = monitor_yield_batch

    @staticmethod
    def validate_standstill_window(
        samples: Sequence[ResetMeasurement],
    ) -> None:
        """Require a continuous measured 3D standstill window."""
        if len(samples) < 21:
            raise ValueError(
                'standstill requires at least 21 measured 100 Hz samples'
            )
        for sample in samples:
            if (
                type(sample.iteration) is not int or sample.iteration < 0
                or type(sample.stamp_ns) is not int or sample.stamp_ns < 0
                or not isinstance(sample.linear_xyz_mps, tuple)
                or len(sample.linear_xyz_mps) != 3
                or not isinstance(sample.angular_xyz_radps, tuple)
                or len(sample.angular_xyz_radps) != 3
            ):
                raise ValueError(
                    'reset twist vectors must each have three values'
                )
        for previous, current in zip(samples, samples[1:]):
            if current.iteration != previous.iteration + 1:
                raise ValueError(
                    'standstill measurement has a missing physics iteration'
                )
            if current.stamp_ns - previous.stamp_ns != 10_000_000:
                raise ValueError(
                    'standstill samples must be consecutive 100 Hz ROS'
                    ' measurements'
                )
        if samples[-1].stamp_ns - samples[0].stamp_ns < 200_000_000:
            raise ValueError('standstill span must be at least 0.20 s ROS')
        for sample in samples:
            values = (
                sample.x_m, sample.y_m, sample.z_m, sample.roll_rad,
                sample.pitch_rad, sample.yaw_rad, *sample.linear_xyz_mps,
                *sample.angular_xyz_radps,
            )
            if (
                type(sample.iteration) is not int or sample.iteration < 0
                or type(sample.stamp_ns) is not int or sample.stamp_ns < 0
                or any(
                    type(value) not in (int, float) or not math.isfinite(value)
                    for value in values
                )
            ):
                raise ValueError(
                    'reset measurement must be complete and finite'
                )
            if any(
                type(value) is not bool
                for value in (
                    sample.contact_healthy, sample.contact_active,
                    sample.footprint_clear,
                )
            ):
                raise ValueError(
                    'reset measurement health flags must be bool'
                )
            if math.sqrt(sum(v * v for v in sample.linear_xyz_mps)) > 0.01:
                raise ValueError(
                    'measured 3D linear standstill limit exceeded'
                )
            if math.sqrt(sum(v * v for v in sample.angular_xyz_radps)) > 0.02:
                raise ValueError(
                    'measured 3D angular standstill limit exceeded'
                )

    @staticmethod
    def validate_target(
        measurement: ResetMeasurement, target: ResetTarget,
    ) -> None:
        """Check measured pose, 3D velocity, contact and clearance."""
        values = (
            measurement.x_m, measurement.y_m, measurement.z_m,
            measurement.roll_rad, measurement.pitch_rad, measurement.yaw_rad,
            *measurement.linear_xyz_mps, *measurement.angular_xyz_radps,
        )
        if any(
            type(value) not in (int, float) or not math.isfinite(value)
            for value in values
        ):
            raise ValueError(
                'post-reset measurement must be complete and finite'
            )
        if (
            abs(measurement.x_m - target.x_m) > 0.01
            or abs(measurement.y_m - target.y_m) > 0.01
        ):
            raise ValueError('measured XY reset error exceeds 0.01 m')
        yaw_error = math.atan2(
            math.sin(measurement.yaw_rad - target.yaw_rad),
            math.cos(measurement.yaw_rad - target.yaw_rad),
        )
        if abs(yaw_error) > 0.02:
            raise ValueError('measured yaw reset error exceeds 0.02 rad')
        if (
            abs(measurement.roll_rad) > 0.05
            or abs(measurement.pitch_rad) > 0.05
        ):
            raise ValueError('measured roll/pitch exceeds 0.05 rad')
        if abs(measurement.z_m - target.z_m) > 0.02:
            raise ValueError('measured Z reset error exceeds 0.02 m')
        if not measurement.contact_healthy or measurement.contact_active:
            raise ValueError('contact must be healthy and clear after reset')
        if not measurement.footprint_clear:
            raise ValueError(
                'reset footprint clearance including 0.05 m is not proven'
            )

    def _remaining(
        self, deadline: float, phase_limit: float, phase: str,
    ) -> float:
        remaining = min(phase_limit, deadline - self._monotonic())
        if remaining <= 0:
            raise TimeoutError(
                f'total reset deadline exhausted during {phase}'
            )
        return remaining

    def _validate_identity_and_freshness(
        self, samples: Sequence[ResetMeasurement], *, after_steady_s: float,
        after_stamp_ns: int | None = None,
    ) -> None:
        if not samples:
            raise ValueError('reset requires fresh measured samples')
        for sample in samples:
            if (
                sample.session_id != self._expected_session_id
                or sample.config_hash != self._expected_config_hash
                or sample.backend_instance_id
                != self._expected_backend_instance_id
                or sample.reset_epoch != self._expected_reset_epoch
                or sample.episode_generation
                != self._expected_episode_generation
                or sample.runtime_generation
                != self._expected_runtime_generation
            ):
                raise ValueError('reset measurement identity mismatch')
            if (
                type(sample.receive_steady_ns) is not int
                or sample.receive_steady_ns < 0
            ):
                raise ValueError(
                    'reset measurement lacks receive steady timestamp'
                )
            receive_s = sample.receive_steady_ns / 1_000_000_000
            if receive_s < after_steady_s or receive_s > self._monotonic():
                raise ValueError(
                    'reset measurement receive timestamp is stale or future'
                )
            now_s = self._monotonic()
            if now_s - receive_s > self.MEASUREMENT_MAX_RECEIVE_AGE_S:
                now_ns = round(now_s * 1_000_000_000)
                receive_age_ns = now_ns - sample.receive_steady_ns
                raise ValueError(
                    'reset measurement exceeds receive freshness: '
                    f'iteration={sample.iteration}, stamp_ns={sample.stamp_ns}, '
                    f'receive_steady_ns={sample.receive_steady_ns}, '
                    f'now_steady_ns={now_ns}, receive_age_ns={receive_age_ns}, '
                    'max_receive_age_ns='
                    f'{round(self.MEASUREMENT_MAX_RECEIVE_AGE_S * 1_000_000_000)}'
                )
            if self._oracle_max_age_ns is not None:
                now_ns = round(self._monotonic() * 1_000_000_000)
                ros_ns = self._now_ros_ns()
                if (type(sample.oracle_receive_steady_ns) is not int
                        or sample.oracle_receive_steady_ns < 0
                        or sample.oracle_receive_steady_ns > now_ns
                        or now_ns - sample.oracle_receive_steady_ns > self._oracle_max_age_ns
                        or sample.oracle_receive_steady_ns < round(after_steady_s * 1_000_000_000)
                        or sample.oracle_stamp_ns != sample.stamp_ns
                        or type(ros_ns) is not int or sample.stamp_ns > ros_ns
                        or ros_ns - sample.stamp_ns > self._oracle_max_age_ns):
                    raise ValueError('reset oracle pair is missing, mismatched, stale or future')
            if (
                after_stamp_ns is not None
                and sample.stamp_ns <= after_stamp_ns
            ):
                raise ValueError(
                    'reset measurement is not newer than reset barrier'
                )

    def _collect_window(
        self, source: Iterable[ResetMeasurement], *, deadline: float,
        after_steady_s: float, after_stamp_ns: int | None = None,
    ) -> tuple[ResetMeasurement, ...]:
        """Kiểm từng cặp lúc ghép; tại quyết định chỉ kiểm lại mẫu cuối.

        Iterator của production phải chờ I/O với budget còn lại của reset.
        Sequence legacy vẫn được kiểm toàn bộ, không bỏ qua tail hỏng.
        """
        if not isinstance(source, Iterable) or isinstance(source, (str, bytes)):
            raise ValueError('post-resume measurement must be a sample sequence or iterator')
        count = len(source) if isinstance(source, Sequence) else 21
        if count < 21:
            raise ValueError('standstill requires at least 21 measured 100 Hz samples')
        if count > 64:
            raise ValueError('reset measurement buffer exceeds 64 samples')
        samples = []
        iterator = iter(source)
        for _ in range(count):
            self._remaining(deadline, self.TOTAL_DEADLINE_S, 'measurement join')
            try:
                sample = next(iterator)
            except StopIteration as error:
                raise ValueError('standstill requires at least 21 measured 100 Hz samples') from error
            self._remaining(deadline, self.TOTAL_DEADLINE_S, 'measurement join')
            self._validate_identity_and_freshness(
                (sample,), after_steady_s=after_steady_s, after_stamp_ns=after_stamp_ns,
            )
            samples.append(sample)
        self.validate_standstill_window(samples)
        self._validate_identity_and_freshness(
            (samples[-1],), after_steady_s=after_steady_s, after_stamp_ns=after_stamp_ns,
        )
        return tuple(samples)

    def _validate_applied_zero_receipt(
        self, fact: AppliedZeroReceiptFact,
    ) -> None:
        """Require an identity-bound zero receipt selected by the backend."""
        if not isinstance(fact, AppliedZeroReceiptFact):
            raise ValueError(
                'reset requires a typed applied zero receipt fact'
            )
        if (
            fact.session_id != self._expected_session_id
            or fact.config_hash != self._expected_config_hash
            or fact.backend_instance_id != self._expected_backend_instance_id
            or fact.episode_generation != self._expected_episode_generation
            or fact.reset_epoch != self._expected_reset_epoch
            or fact.runtime_generation != self._expected_runtime_generation
        ):
            raise ValueError('applied zero receipt identity mismatch')
        if (
            type(fact.source) is not int or fact.source != 4
            or fact.source_instance_id
            != self._expected_safe_stop_source_instance_id
            or type(fact.source_instance_id) is not int
            or type(fact.source_sequence) is not int
            or fact.source_sequence <= 0
            or type(fact.step_index) is not int
            or fact.step_index != 0
            or fact.transition_id != ''
            or fact.final_publisher_instance_id
            != self._expected_final_publisher_instance_id
            or type(fact.final_publish_sequence) is not int
            or fact.final_publish_sequence <= 0
        ):
            raise ValueError(
                'applied zero receipt is not a bound SAFE_STOP'
            )
        if (
            not isinstance(fact.twist, tuple) or len(fact.twist) != 6
            or any(
                type(value) not in (int, float) or not math.isfinite(value)
                for value in fact.twist
            )
            or any(value != 0.0 for value in fact.twist)
        ):
            raise ValueError(
                'selected SAFE_STOP receipt payload must be finite zero'
            )
        if (
            type(fact.applied_receipt_valid) is not bool
            or not fact.applied_receipt_valid
            or type(fact.local_zero_override) is not bool
            or fact.local_zero_override
            or fact.applied_final_publisher_instance_id
            != fact.final_publisher_instance_id
            or fact.applied_final_publish_sequence
            != fact.final_publish_sequence
        ):
            raise ValueError(
                'backend did not apply the selected zero receipt key'
            )
        if (
            type(fact.barrier_stamp_ns) is not int
            or type(fact.receipt_stamp_ns) is not int
            or type(fact.applied_sim_stamp_ns) is not int
            or type(fact.applied_physics_iteration) is not int
            or fact.barrier_stamp_ns < 0
            or fact.barrier_stamp_ns != self._expected_barrier_stamp_ns
            or fact.receipt_stamp_ns <= fact.barrier_stamp_ns
            or fact.applied_sim_stamp_ns < fact.receipt_stamp_ns
            or fact.applied_physics_iteration <= 0
        ):
            raise ValueError(
                'applied zero receipt timing/barrier proof is invalid'
            )
        if self._now_ros_ns is not None:
            now_ros_ns = self._now_ros_ns()
            if type(now_ros_ns) is not int or fact.applied_sim_stamp_ns > now_ros_ns:
                raise ValueError('applied zero receipt application stamp is future')
        now_ns = int(self._monotonic() * 1_000_000_000)
        if (
            type(fact.receive_steady_ns) is not int
            or fact.receive_steady_ns < 0
            or fact.receive_steady_ns > now_ns
            or now_ns - fact.receive_steady_ns > 100_000_000
        ):
            raise ValueError(
                'applied zero receipt proof is stale or future'
            )

    def execute(
        self, *, target: ResetTarget,
        measured_standstill: Iterable[ResetMeasurement],
        applied_zero_receipt: AppliedZeroReceiptFact | Callable[[], AppliedZeroReceiptFact],
        reset_emulator_and_buffers: Callable[[], None],
        reset_deadline: float | None = None,
        paused_hold_s: float = 0.0,
    ) -> ResetFacts:
        """Perform bounded reset actions and return fresh measured facts."""
        start = self._monotonic()
        deadline = start + self.TOTAL_DEADLINE_S
        if reset_deadline is not None:
            if type(reset_deadline) not in (int, float) or not math.isfinite(reset_deadline):
                raise ValueError('reset deadline must be finite')
            deadline = min(deadline, reset_deadline)
        if type(paused_hold_s) not in (int, float) or not math.isfinite(paused_hold_s) or paused_hold_s < 0:
            raise ValueError('pause hold must be finite and non-negative')
        self._remaining(deadline, self.TOTAL_DEADLINE_S, 'start')
        if not callable(applied_zero_receipt):
            self._validate_applied_zero_receipt(applied_zero_receipt)
        measured_standstill = self._collect_window(
            measured_standstill, deadline=min(deadline, start + 5.0),
            after_steady_s=start - 5.0,
        )
        if callable(applied_zero_receipt):
            applied_zero_receipt = applied_zero_receipt()
        self._validate_applied_zero_receipt(applied_zero_receipt)
        self._validate_identity_and_freshness(
            (measured_standstill[-1],), after_steady_s=start - 5.0,
        )
        self._remaining(min(deadline, start + 5.0), 5.0, 'standstill/W1 proof')
        pre_reset_stamp = max(measured_standstill[-1].stamp_ns, applied_zero_receipt.applied_sim_stamp_ns)
        pause_budget = self._remaining(deadline, self.SERVICE_TIMEOUT_S, 'pause service')
        if self._native_pause is not None:
            pause_ack = self._native_pause(applied_zero_receipt, pause_budget)
        else:
            pause_ack = self._services.control_world(
                world_name=self.WORLD, pause=True, timeout_s=pause_budget,
            )
        if type(pause_ack) is not bool or not pause_ack:
            raise TimeoutError(
                'Gazebo pause service failed or exceeded its shared 1 s '
                'deadline'
            )
        pause_confirmed = self._confirmed_state(
            True, self._remaining(
                deadline, self.PAUSE_RESUME_TIMEOUT_S,
                'pause confirmation',
            ),
        )
        if type(pause_confirmed) is not bool or not pause_confirmed:
            raise TimeoutError('world pause was not confirmed within 2 s')
        if paused_hold_s:
            if self._remaining(deadline, self.TOTAL_DEADLINE_S, 'paused hold') < paused_hold_s:
                raise TimeoutError('reset deadline cannot cover requested paused hold')
            self._sleep(paused_hold_s)
            self._remaining(deadline, self.TOTAL_DEADLINE_S, 'paused hold')
        pose_ack = self._services.set_entity_pose(
            world_name=self.WORLD, entity_name=self.ENTITY, target=target,
            timeout_s=self._remaining(
                deadline, self.SERVICE_TIMEOUT_S, 'set pose service',
            ),
        )
        if type(pose_ack) is not bool or not pose_ack:
            raise TimeoutError(
                'SetEntityPose did not acknowledge within its shared 1 s '
                'deadline'
            )
        self._remaining(deadline, self.SERVICE_TIMEOUT_S, 'emulator reset')
        reset_emulator_and_buffers()
        resume_ack = self._services.control_world(
            world_name=self.WORLD, pause=False,
            timeout_s=self._remaining(
                deadline, self.SERVICE_TIMEOUT_S, 'resume service',
            ),
        )
        if type(resume_ack) is not bool or not resume_ack:
            raise TimeoutError(
                'Gazebo resume service failed or exceeded its shared 1 s '
                'deadline'
            )
        resumed_at = self._monotonic()
        resume_confirmed = self._confirmed_state(
            False, self._remaining(
                deadline, self.PAUSE_RESUME_TIMEOUT_S,
                'resume confirmation',
            ),
        )
        if type(resume_confirmed) is not bool or not resume_confirmed:
            raise TimeoutError('world resume was not confirmed within 2 s')
        self._remaining(
            deadline, self.PAUSE_RESUME_TIMEOUT_S, 'post-resume settling',
        )
        settled = self._collect_window(
            self._measurement(), deadline=min(deadline, resumed_at + self.PAUSE_RESUME_TIMEOUT_S),
            after_steady_s=resumed_at, after_stamp_ns=pre_reset_stamp,
        )
        for sample in settled:
            self.validate_target(sample, target)
        self._validate_identity_and_freshness(
            (settled[-1],), after_steady_s=resumed_at, after_stamp_ns=pre_reset_stamp,
        )
        self._remaining(deadline, self.TOTAL_DEADLINE_S, 'completion')
        measured = settled[-1]
        return ResetFacts(
            True, pose_ack, True, True, measured, applied_zero_receipt,
        )

    async def _await_bounded(self, invoke, *, deadline, cap_s, phase):
        import asyncio
        import inspect
        phase_deadline = min(deadline, self._monotonic() + cap_s)
        self._remaining(phase_deadline, cap_s, phase)
        value = invoke()
        try:
            budget = self._remaining(phase_deadline, cap_s, phase)
        except BaseException:
            if inspect.iscoroutine(value):
                value.close()
            raise
        if inspect.isawaitable(value):
            value = await asyncio.wait_for(value, timeout=budget)
        self._remaining(phase_deadline, cap_s, phase)
        return value

    @staticmethod
    def _validate_async_measurement_fields(sample):
        if (not isinstance(sample, ResetMeasurement)
                or type(sample.iteration) is not int or sample.iteration < 0
                or type(sample.stamp_ns) is not int or sample.stamp_ns < 0
                or not isinstance(sample.linear_xyz_mps, tuple) or len(sample.linear_xyz_mps) != 3
                or not isinstance(sample.angular_xyz_radps, tuple) or len(sample.angular_xyz_radps) != 3):
            raise ValueError('reset measurement shape/iteration invalid')
        values = (sample.x_m, sample.y_m, sample.z_m, sample.roll_rad,
                  sample.pitch_rad, sample.yaw_rad, *sample.linear_xyz_mps, *sample.angular_xyz_radps)
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
            raise ValueError('reset measurement must be complete and finite')
        if any(type(flag) is not bool for flag in
               (sample.contact_healthy, sample.contact_active, sample.footprint_clear)):
            raise ValueError('reset measurement health flags must be bool')

    def _validate_async_sample_traced(self, sample, *, after_steady_s, after_stamp_ns=None):
        trace = self._validation_trace
        started_ns = time.monotonic_ns() if trace is not None else None
        success = False
        try:
            self._validate_async_measurement_fields(sample)
            self._validate_identity_and_freshness((sample,), after_steady_s=after_steady_s,
                                                  after_stamp_ns=after_stamp_ns)
            success = True
        finally:
            if trace is not None:
                try:
                    trace(sample, started_ns, time.monotonic_ns(), success)
                except Exception:
                    pass  # Diagnostics must not replace a validation result or error.

    async def _collect_window_async(self, source, *, deadline, after_steady_s,
                                    after_stamp_ns=None, braking_start_stamp_ns=None, enforce_braking=False):
        """Kiểm từng cặp khi đến, chờ 21 mẫu đứng yên trong budget đã chốt.

        Mẫu còn braking không được tính vào cửa sổ. Gap/invalid/freshness lỗi
        vẫn fail; không xóa lỗi nguồn để tìm một tail xanh.
        """
        if not hasattr(source, '__aiter__'):
            raise TypeError('B23 reset measurement source must be async iterable')
        import asyncio
        iterator, samples, previous = source.__aiter__(), [], None
        braking_origin = braking_start_stamp_ns
        while len(samples) < 21:
            try:
                sample = await self._await_bounded(lambda: anext(iterator), deadline=deadline,
                    cap_s=self.TOTAL_DEADLINE_S, phase='measurement join')
            except StopAsyncIteration as error:
                raise ValueError('standstill requires at least 21 measured 100 Hz samples') from error
            self._validate_async_sample_traced(sample, after_steady_s=after_steady_s,
                                               after_stamp_ns=after_stamp_ns)
            if previous is not None:
                if sample.iteration != previous.iteration + 1:
                    raise ValueError('standstill measurement has a missing physics iteration')
                if sample.stamp_ns - previous.stamp_ns != 10_000_000:
                    raise ValueError('standstill samples must be consecutive 100 Hz ROS measurements')
            previous = sample
            if braking_origin is None:
                braking_origin = sample.stamp_ns
            if sample.stamp_ns < braking_origin:
                raise ValueError('braking origin is future relative to measurement')
            moving = (math.sqrt(sum(v * v for v in sample.linear_xyz_mps)) > 0.01
                or math.sqrt(sum(v * v for v in sample.angular_xyz_radps)) > 0.02)
            if moving:
                samples.clear()
            if enforce_braking and not samples and sample.stamp_ns - braking_origin > 2_000_000_000:
                raise TimeoutError('braking exceeded 2 s ROS before continuous standstill')
            if moving:
                await asyncio.sleep(0)
                continue
            samples.append(sample)
            if len(samples) < 21:
                await asyncio.sleep(0)
        self.validate_standstill_window(samples)
        self._validate_identity_and_freshness((samples[-1],), after_steady_s=after_steady_s,
                                              after_stamp_ns=after_stamp_ns)
        return tuple(samples)

    async def execute_async(self, *, target, measured_standstill, applied_zero_receipt,
                            reset_emulator_and_buffers, reset_deadline, paused_hold_s=0.,
                            stop_deadline=None, braking_start_stamp_ns=None):
        """Đường B2.3 async: native pause bắt buộc; không spin executor lồng/thread ẩn."""
        if self._native_pause is None or self._oracle_max_age_ns is None:
            raise ValueError('B23 async reset requires native pause and dual-clock profile')
        start = self._monotonic()
        if (type(reset_deadline) not in (int, float) or not math.isfinite(reset_deadline)
                or type(paused_hold_s) not in (int, float) or not math.isfinite(paused_hold_s)
                or paused_hold_s < 0):
            raise ValueError('B23 reset deadline/hold invalid')
        deadline = min(reset_deadline, start + self.TOTAL_DEADLINE_S)
        self._remaining(deadline, self.TOTAL_DEADLINE_S, 'start')
        if not callable(applied_zero_receipt):
            self._validate_applied_zero_receipt(applied_zero_receipt)
        if (stop_deadline is not None and (type(stop_deadline) not in (int,float) or not math.isfinite(stop_deadline))
                or braking_start_stamp_ns is not None and (type(braking_start_stamp_ns) is not int or braking_start_stamp_ns < 0)):
            raise ValueError('stop deadline/braking source stamp invalid')
        stop_end = min(deadline, start+5., stop_deadline if stop_deadline is not None else start+5.)
        import asyncio
        measurement_iterator = measured_standstill.__aiter__()
        measured = await self._collect_window_async(measurement_iterator,
            deadline=stop_end, after_steady_s=start - 5.,
            braking_start_stamp_ns=braking_start_stamp_ns, enforce_braking=True)
        # W1 may take longer than the receive-age budget while Gazebo catches
        # up. Continue joining the same real measurement stream during that
        # wait; the decision still requires a fresh tail and the original
        # zero-proof age, with no renewed deadline or relaxed threshold.
        window = list(measured)
        changed = asyncio.Event()
        monitor_error = []
        first_failure = []
        braking_origin = (braking_start_stamp_ns if braking_start_stamp_ns is not None
                          else measured[0].stamp_ns)

        async def monitor_standstill_tail():
            previous = window[-1]
            since_yield = 0
            batch_started_ns = time.monotonic_ns()
            try:
                while self._monotonic() < stop_end:
                    sample = await self._await_bounded(
                        lambda: anext(measurement_iterator), deadline=stop_end,
                        cap_s=self.TOTAL_DEADLINE_S, phase='standstill freshness monitor')
                    self._validate_async_sample_traced(sample, after_steady_s=start - 5.)
                    if sample.iteration != previous.iteration + 1:
                        raise ValueError('standstill measurement has a missing physics iteration')
                    if sample.stamp_ns - previous.stamp_ns != 10_000_000:
                        raise ValueError('standstill samples must be consecutive 100 Hz ROS measurements')
                    previous = sample
                    moving = (math.sqrt(sum(v * v for v in sample.linear_xyz_mps)) > 0.01
                        or math.sqrt(sum(v * v for v in sample.angular_xyz_radps)) > 0.02)
                    if moving:
                        window.clear()
                        if sample.stamp_ns - braking_origin > 2_000_000_000:
                            raise TimeoutError('braking exceeded 2 s ROS before continuous standstill')
                    else:
                        window.append(sample)
                        if len(window) > 21:
                            del window[0]
                        if len(window) == 21:
                            self.validate_standstill_window(window)
                    changed.set()
                    since_yield += 1
                    # Giới hạn mẫu ready và nhường ngay khi phát hiện đang chuyển động.
                    if (moving or since_yield >= self._monitor_yield_batch
                            or time.monotonic_ns() - batch_started_ns >= 1_000_000):
                        await asyncio.sleep(0)
                        since_yield = 0
                        batch_started_ns = time.monotonic_ns()
            except StopAsyncIteration:
                return
            except BaseException as error:
                monitor_error.append(error)
                if not isinstance(error, asyncio.CancelledError) and not first_failure:
                    first_failure.append(error)
                changed.set()

        monitor_task = asyncio.create_task(monitor_standstill_tail(),
            name='b23-reset-standstill-freshness-monitor')
        try:
            if callable(applied_zero_receipt):
                import inspect
                async def acquire_w1():
                    try:
                        value = applied_zero_receipt()
                        return await value if inspect.isawaitable(value) else value
                    except asyncio.CancelledError:
                        raise
                    except BaseException as error:
                        if not first_failure:
                            first_failure.append(error)
                        raise
                w1_error = None
                try:
                    applied_zero_receipt = await self._await_bounded(acquire_w1,
                        deadline=stop_end, cap_s=5., phase='W1 acquisition')
                except asyncio.CancelledError:
                    raise
                except BaseException as error:
                    w1_error = error
                if w1_error is not None:
                    if first_failure and first_failure[0] is not w1_error:
                        first_failure[0].add_note(
                            f'W1 secondary error: {type(w1_error).__name__}: {w1_error}')
                        raise first_failure[0]
                    raise w1_error
            if monitor_error:
                raise monitor_error[0]
            self._validate_applied_zero_receipt(applied_zero_receipt)
            while True:
                if monitor_error:
                    raise monitor_error[0]
                if (len(window) == 21
                        and window[-1].stamp_ns >= applied_zero_receipt.applied_sim_stamp_ns
                        and window[-1].iteration >= applied_zero_receipt.applied_physics_iteration):
                    break
                if monitor_task.done():
                    if len(window) < 21:
                        raise ValueError('standstill window was lost before W1 decision')
                    if (window[-1].stamp_ns < applied_zero_receipt.applied_sim_stamp_ns
                            or window[-1].iteration < applied_zero_receipt.applied_physics_iteration):
                        raise ValueError('fresh standstill sample does not reach W1 application')
                    break
                self._validate_applied_zero_receipt(applied_zero_receipt)
                if len(window) == 21:
                    self._validate_identity_and_freshness(
                        (window[-1],), after_steady_s=start - 5.)
                remaining = min(stop_end - self._monotonic(),
                    0.1 - max(0., self._monotonic()
                        - applied_zero_receipt.receive_steady_ns / 1_000_000_000))
                if remaining <= 0:
                    raise TimeoutError('fresh standstill window did not reach W1 within zero-proof freshness')
                changed.clear()
                if monitor_error or (len(window) == 21
                        and window[-1].stamp_ns >= applied_zero_receipt.applied_sim_stamp_ns
                        and window[-1].iteration >= applied_zero_receipt.applied_physics_iteration):
                    continue
                try:
                    await asyncio.wait_for(changed.wait(), timeout=remaining)
                except asyncio.TimeoutError as error:
                    raise TimeoutError('fresh standstill window did not reach W1 within zero-proof freshness') from error
            measured = tuple(window)
            self.validate_standstill_window(measured)
            self._validate_identity_and_freshness(
                (measured[-1],), after_steady_s=start - 5.)
            self._validate_applied_zero_receipt(applied_zero_receipt)
        finally:
            if not monitor_task.done():
                monitor_task.cancel()
            await asyncio.gather(monitor_task, return_exceptions=True)
        self._remaining(stop_end, 5., 'standstill/W1 proof')
        pre_reset_stamp = max(measured[-1].stamp_ns, applied_zero_receipt.applied_sim_stamp_ns)
        pause_budget = self._remaining(deadline, self.SERVICE_TIMEOUT_S, 'pause service')
        pause_ack = await self._await_bounded(lambda: self._native_pause(applied_zero_receipt, pause_budget),
            deadline=deadline, cap_s=pause_budget, phase='pause service')
        if type(pause_ack) is not bool or not pause_ack:
            raise TimeoutError('native pause did not acknowledge within shared 1 s deadline')
        confirmation_budget = self._remaining(deadline, self.PAUSE_RESUME_TIMEOUT_S, 'pause confirmation')
        paused = await self._await_bounded(lambda: self._confirmed_state(True, confirmation_budget),
            deadline=deadline, cap_s=confirmation_budget, phase='pause confirmation')
        if type(paused) is not bool or not paused:
            raise TimeoutError('world pause was not confirmed within 2 s')
        if paused_hold_s:
            if self._remaining(deadline, self.TOTAL_DEADLINE_S, 'paused hold') < paused_hold_s:
                raise TimeoutError('reset deadline cannot cover requested paused hold')
            await self._await_bounded(lambda: self._sleep(paused_hold_s), deadline=deadline,
                cap_s=self.TOTAL_DEADLINE_S, phase='paused hold')
        pose_budget = self._remaining(deadline, self.SERVICE_TIMEOUT_S, 'set pose service')
        pose_ack = await self._await_bounded(lambda: self._services.set_entity_pose(world_name=self.WORLD,
            entity_name=self.ENTITY, target=target, timeout_s=pose_budget),
            deadline=deadline, cap_s=pose_budget, phase='set pose service')
        if type(pose_ack) is not bool or not pose_ack:
            raise TimeoutError('SetEntityPose did not acknowledge within shared 1 s deadline')
        await self._await_bounded(reset_emulator_and_buffers, deadline=deadline,
            cap_s=self.SERVICE_TIMEOUT_S, phase='emulator reset')
        resume_budget = self._remaining(deadline, self.SERVICE_TIMEOUT_S, 'resume service')
        resume_ack = await self._await_bounded(lambda: self._services.control_world(world_name=self.WORLD,
            pause=False, timeout_s=resume_budget), deadline=deadline, cap_s=resume_budget, phase='resume service')
        if type(resume_ack) is not bool or not resume_ack:
            raise TimeoutError('Gazebo resume service failed within shared 1 s deadline')
        resumed_at = self._monotonic()
        confirmation_budget = self._remaining(deadline, self.PAUSE_RESUME_TIMEOUT_S, 'resume confirmation')
        resumed = await self._await_bounded(lambda: self._confirmed_state(False, confirmation_budget),
            deadline=deadline, cap_s=confirmation_budget, phase='resume confirmation')
        if type(resumed) is not bool or not resumed:
            raise TimeoutError('world resume was not confirmed within 2 s')
        settled = await self._collect_window_async(self._measurement(),
            deadline=min(deadline, resumed_at + self.PAUSE_RESUME_TIMEOUT_S),
            after_steady_s=resumed_at, after_stamp_ns=pre_reset_stamp)
        for sample in settled:
            self.validate_target(sample, target)
        self._validate_identity_and_freshness((settled[-1],), after_steady_s=resumed_at,
                                              after_stamp_ns=pre_reset_stamp)
        self._remaining(deadline, self.TOTAL_DEADLINE_S, 'completion')
        return ResetFacts(True, pose_ack, True, True, settled[-1], applied_zero_receipt)
