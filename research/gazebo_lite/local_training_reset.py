from __future__ import annotations
import math
from typing import Sequence
from dataclasses import dataclass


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


class Reset:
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
