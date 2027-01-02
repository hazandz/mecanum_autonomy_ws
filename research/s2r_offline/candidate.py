"""Kiểm tra ngoại tuyến. Không có đầu ra điều khiển hay quyền chạy."""
import math
from dataclasses import dataclass
import numpy as np

import lidar
import sensor
import rx
from audit import endpoints, epoch
from minbin import select
from mecanum_base_bridge.uart_v1_codec import TelemetryPacket
from mecanum_base_bridge.wheel_odometry import WheelOdometry


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def blockers(diagnosis, *, fd_owners=None, lock=None, baseline=None, latest=None,
             age=None, isolation=None, protection=None, a1=None, authority=None,
             aux=2, owner_reset=None, reconnect=None):
    """Danh sách thiếu sót, không thể cấp phép. FD và khóa chỉ là mô hình."""
    failures = ['OFFLINE_ONLY', 'NO_LIVE_BINDING']
    state = diagnosis.get('state_id')
    if type(state) is not int or state != 3 or endpoints(
            diagnosis.get('endpoint'), diagnosis.get('sub'), state) != 'ACTIVE_RECHECK_SAMPLES':
        failures.append('LIFECYCLE')
    if baseline is None or latest is None:
        failures.append('NO_BASELINE_OR_NEW_EPOCH')
    elif (type(baseline) is not tuple or type(latest) is not tuple
          or len(baseline) != 3 or len(latest) != 3 or type(age) not in (float, int) or epoch(baseline, latest, age)
          != 'EPOCH_CHANGED_PROVENANCE_REQUIRED' or owner_reset is not True):
        failures.append('EPOCH_OR_FRESHNESS')
    if fd_owners != ('MOCK_U6',) or lock != 'MOCK_U6' or reconnect is not False:
        failures.append('EXCLUSIVITY')
    for flag, key in ((isolation, 'ISOLATION'), (protection, 'HARD_PROTECTION'),
                      (authority, 'AUTHORITY'), (a1, 'A1')):
        if flag is not True:
            failures.append(key)
    if type(aux) is not int or aux != 0:
        failures.append('ESTOP_UNKNOWN_OR_ACTIVE')
    return failures


def status_check(record, *, boot, reset, sequence, digest):
    """Kiểm chặt thêm lớp sau U6. Mốc chờ 500/200 ms do harness kiểm riêng."""
    check(record['schema_version'] == 'wp07_u6_config_only_bench/v1'
          and record['result'] == 'observed' and record['error'] is None
          and record['termination_reason'] == 'finite_observation_window_elapsed', 'result')
    check(type(digest) is str and len(digest) == 64 and
          all(ch in '0123456789abcdef' for ch in digest), 'digest')
    inv = record['invocation']
    check(inv['a1_precondition_owner_confirmed'] is True and record['a1_observation']
          == 'no_complete_frame_observed_during_finite_window', 'A1')
    tx = record['tx_counts']
    check(all(type(x) is int for x in tx.values()) and tx == dict(
        command=0, config_request=1, config_request_attempts=1,
        write_attempts=1, write_successes=1), 'TX')
    r = record['rx_counts']
    n = len(record['counter_observations'])
    check(all(type(x) is int for x in r.values()) and n > 0 and
          r['telemetry'] == n and r['complete_frames'] == r['valid_frames'] == n+1
          and r['trailing_partial_bytes'] == 0, 'RX')
    s = record['config_status']
    check(all(type(v) is int for v in (boot, reset, sequence, record['boot_id'],
          record['epoch'], inv['reset_epoch'], inv['config_sequence'], s['config_sequence'],
          s['reset_epoch'], s['config_status'], s['reject_reason'])), 'type')
    check(0 < boot < 2**64 and 0 <= reset < 2**32 and 0 < sequence < 2**32
          and record['boot_id'] == boot and record['epoch'] == inv['reset_epoch'] == reset
          and inv['config_sequence'] == sequence and record['hardware_config_hash'] == digest
          and s == dict(config_sequence=sequence, reset_epoch=reset, hardware_config_hash=digest,
                        config_status=1, reject_reason=0), 'CONFIG_STATUS')


ORDER = ('FL', 'FR', 'RL', 'RR')


def counters(values):
    check(type(values) is dict and set(values) == set(ORDER), 'channels')
    result = tuple(values[k] for k in ORDER)
    check(all(type(v) is int and -2**63 <= v < 2**63 for v in result), 'int64')
    return result


class Observer:
    """Một chuỗi chỉ để phân tích. UNKNOWN=2 là nhãn U6, luôn cấm cấp ra policy."""
    def __init__(self, session, geometry=None):
        b, e, _, _, mode = session
        check(type(b) is int and 0 < b < 2**64 and type(e) is int and 0 <= e < 2**32
              and mode in ('HISTORICAL_REAL_FIELDS', 'SIM_OR_SYNTHETIC'), 'session')
        check(type(session) is tuple and all(type(h) is str and len(h) == 64
              and all(c in '0123456789abcdef' for c in h) for h in session[2:4]), 'source')
        self.session = session
        self.od = None if geometry is None else WheelOdometry(*geometry)
        self.previous = None
        self.aborted = False

    def push(self, packet, stamp, *, wire=False):
        check(not self.aborted, 'aborted')
        self.aborted = True
        if wire:
            check(self.session[4] == 'SIM_OR_SYNTHETIC', 'wire')
            packet = rx.decode(packet)
        msg, dt = rx.project(packet, stamp, self.session, self.previous)
        check(packet.estop_aux_active == 2 and packet.last_accepted_command_sequence == 0
              and not packet.mcu_fault_bits, 'U6')
        delta = None
        if self.previous:
            prev, host, _ = self.previous
            check(dt is not None and stamp-host < 200_000_000 and dt < 200_000,
                  msg.status[0].message + '/deadline')
            delta = tuple(x-y for x, y in zip(rx.ticks(packet), rx.ticks(prev), strict=True))
        odom = self.od.update(packet, stamp) if self.od else None
        if self.od and self.previous:
            check(odom is not None and all(math.isfinite(x) for x in (
                odom.vx, odom.vy, odom.wz, odom.x, odom.y, odom.yaw)), 'FK')
        self.previous = packet, stamp, self.session
        self.aborted = False
        return dt, delta, odom


def x3(scan, cloud, previous_ns):
    """Trả min theo góc thực của ô sau sửa. None là thiếu, không bù khoảng trống."""
    t = scan.header.stamp
    check(type(t.sec) is int and type(t.nanosec) is int and 0 <= t.nanosec < 10**9
          and type(previous_ns) is int and 0 < previous_ns < t.sec*10**9+t.nanosec,
          'scan clock')
    out, rec, _, trace = select(scan, cloud)
    sectors = [None]*72
    for i, r in enumerate(out.ranges):
        if r == 0:
            continue
        check(math.isfinite(r) and out.range_min <= r <= out.range_max, 'range')
        j = lidar._sector(out.angle_min+i*out.angle_increment)
        if sectors[j] is None or r < sectors[j]:
            sectors[j] = r
    check(any(v is not None for v in sectors), 'empty')
    return tuple(sectors), rec, trace


@dataclass(frozen=True)
class Fixture:
    source: str
    frame: str
    generation: int
    sample: sensor.Sample


def verify81(mode, scan, reference, twist, previous, *, generation, epoch_id, tick):
    """Đối chiếu duy nhất fixture tổng hợp của sensor.assemble, chỉ trả byte tổng hợp để so sánh."""
    check(mode == 'SIM_OR_SYNTHETIC' and type(generation) is int and generation > 0
          and type(tick) is int and tick > 0, 'offline')
    for f, tag, frame in ((scan, sensor.SRC, 'lidar_frame'), (reference, 'LOCAL_GOAL', 'odom'),
                          (twist, 'FK', 'base_link'), (previous, 'Q23', 'base_link')):
        check(type(f) is Fixture and type(f.sample) is sensor.Sample and type(f.generation) is int and f.generation == generation
              and f.source == f.sample.source == tag and f.frame == frame, 'provenance')
    goal = reference.sample
    check(all(type(v) is int for v in (goal.epoch, goal.tick, goal.ns)) and
          (goal.epoch, goal.tick, goal.ns) == (epoch_id, tick, tick*10**7), 'reference')
    ranges = scan.sample.data
    check(type(ranges) is tuple and len(ranges) == 360 and all(type(x) in (int, float) and math.isfinite(x)
          and sensor.G.minimum <= x <= sensor.G.maximum for x in ranges), 'scan')
    pose, measured = twist.sample.data
    for group, size in ((pose, 3), (measured, 3), (goal.data, 2), (previous.sample.data, 3)):
        check(type(group) is tuple and len(group) == size and
              all(type(v) in (int, float) and math.isfinite(v) for v in group), 'features')
    # Chỉ fixture SI tổng hợp dùng thang của profile nghiên cứu.
    issued = sensor.Sample(previous.sample.epoch, previous.sample.tick, previous.sample.ns,
                           tuple(x/v for x, v in zip(previous.sample.data, sensor.V, strict=True)),
                           previous.source)
    obs, _ = sensor.assemble(epoch_id, tick, goal.data, scan.sample, twist.sample, issued)
    check(obs.shape == (81,) and obs.dtype == np.float32 and not obs.flags.writeable, '81D')
    return obs.tobytes()


def verify_record(record, *, boot, reset, sequence, digest, source_sha256, host_stamps_ns):
    """Kiểm cả phiên với mốc thu độc lập. Không suy ra mốc host từ đồng hồ MCU."""
    status_check(record, boot=boot, reset=reset, sequence=sequence, digest=digest)
    stream = Observer((boot, reset, digest, source_sha256, 'HISTORICAL_REAL_FIELDS'))
    for row, stamp in zip(record['counter_observations'], host_stamps_ns, strict=True):
        packet = TelemetryPacket(row['telemetry_sequence'], row['mcu_boot_id'],
                                 row['reset_epoch'], row['mcu_monotonic_time_us'],
                                 *counters(row['cumulative_ticks']),
                                 row['last_accepted_command_sequence'],
                                 row['mcu_fault_bits'], row['estop_aux_active'])
        _, delta, _ = stream.push(packet, stamp)
        claimed = row['delta_ticks']
        check(delta == (None if claimed is None else counters(claimed)), 'delta')
