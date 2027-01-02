"""U6 trong bộ nhớ. Không nhập module transport, không xuất JSON của harness."""
from dataclasses import replace
from pathlib import Path
import unittest

from candidate import blockers, status_check, Observer
from mecanum_base_bridge import uart_v1_codec as codec
from mecanum_base_bridge.uart_config_only_bench import run_bench

repo = Path(__file__).resolve().parents[2]
MANIFEST = repo / "firmware_STM32/Test/wp07/hardware_manifest.yaml"
H = 'efe7d25a2a26fa4a83000959cc3060826793b74dbedca7b1c2e2a881d3d1ed06'
binding = dict(boot=7, reset=4, sequence=1, digest=H)
status = codec.ConfigStatusPacket(1, 4, bytes.fromhex(H), 7, 1, 0)


def tele(i):
    # Dữ liệu tổng hợp trong bộ nhớ, không phải bản ghi từ phần cứng.
    return codec.TelemetryPacket(i+1, 7, 4, 1+i*20000, i, i, i, i, 0, 0, 2)


def frame(p):
    # Mã hóa lại trường đã giải mã để kích thích mock, không phải wire lịch sử.
    if type(p) is codec.ConfigStatusPacket:
        return codec.build_wire_frame(3, codec.serialize_config_status(p))
    return codec.build_wire_frame(2, codec.serialize_telemetry(p))


class Fake:
    def __init__(self, mode, chunks):
        self.now = 0.
        self.mode = mode
        self.chunks = iter(chunks)
        self.opens = self.closes = 0
        self.attempts = []

    def advance(self, dt):
        self.now += dt

    def open(self):
        self.opens += 1
        return self.mode != 'locked'

    def read(self, count):
        if not self.attempts:
            if self.mode == 'a1_rx':
                return frame(tele(0))
            if self.mode == 'a1_partial' and self.now == 0:
                self.advance(.001)
                return b'x'
            return b''
        if self.mode == 'disconnect':
            raise OSError('MOCK')
        if self.mode == 'interrupt':
            raise KeyboardInterrupt
        if self.mode == 'late':
            self.advance(.501)
        return next(self.chunks, b'')

    def write(self, data):
        self.attempts.append(data)
        if self.mode == 'write_error':
            raise OSError('MOCK')

    def close(self):
        self.closes += 1
        if self.mode == 'close_error':
            raise OSError('MOCK')


class Harness(unittest.TestCase):
    run_u6 = staticmethod(run_bench)

    def exercise(self, mode, expected, chunks=None, duration=.12):
        if chunks is None:
            chunks = [frame(status), frame(tele(0)), frame(tele(1))]
        fake = Fake(mode, chunks)
        out = self.run_u6(transport=fake, serial_device='MOCK_ONLY', manifest_path=MANIFEST,
                          reset_epoch=4, config_sequence=1, duration=duration,
                          a1_window=.01, output_path=repo.parent/'unused.mock',
                          confirm_a1_precondition=mode != 'unconfirmed',
                          source_fingerprint={'mode': 'SYNTHETIC'}, repository_root=repo,
                          clock=lambda: fake.now, sleeper=fake.advance)
        self.assertEqual((fake.opens, fake.closes), (int(mode != 'unconfirmed'), 1))
        self.assertEqual(len(fake.attempts), int(mode not in ('locked', 'unconfirmed', 'a1_partial', 'a1_rx')))
        frames = [codec.decode_frame(data) for data in fake.attempts]
        commands = sum(f.message_type == 1 for f in frames)
        self.assertEqual(commands, 0)
        for f in frames:
            self.assertEqual((f.protocol_version, f.message_type, len(f.payload)), (1, 3, 40))
            self.assertEqual(codec.parse_config_request(f.payload), codec.ConfigRequestPacket(1, 4, bytes.fromhex(H)))
        self.assertEqual(out['termination_reason'], expected)
        print('MOCK', mode, fake.opens, len(frames), commands, fake.closes, expected)
        return out

    def test_startup(self):
        for mode, code in [('locked', 'serial_open_backoff'), ('unconfirmed', 'ValueError'),
                           ('a1_partial', 'incomplete_preconfig_frame'), ('a1_rx', 'preconfig_telemetry_received')]:
            with self.subTest(mode=mode):
                self.exercise(mode, code)

    def test_no_reconnect_or_command(self):
        for mode, code in [('disconnect', 'OSError'), ('write_error', 'OSError'),
                           ('interrupt', 'interrupted'), ('close_error', 'transport_close_error')]:
            with self.subTest(mode=mode):
                self.exercise(mode, code)

    def test_deadlines(self):
        self.exercise('late', 'config_status_timeout', duration=.7)
        self.exercise('empty', 'config_status_timeout', [], .6)
        self.exercise('initial', 'telemetry_initial_timeout', [frame(status)], .3)
        self.exercise('stale', 'telemetry_freshness_timeout', duration=.3)

    def test_status(self):
        for name, value, code in [('config_sequence', 2, 'config_sequence_mismatch'),
                                  ('reset_epoch', 5, 'config_epoch_mismatch'),
                                  ('hardware_config_hash', bytes(32), 'config_hash_mismatch'),
                                  ('mcu_boot_id', 0, 'invalid_boot_id'),
                                  ('config_status', 2, 'config_rejected')]:
            with self.subTest(name=name):
                self.exercise(name, code, [frame(replace(status, **{name: value}))])
        self.exercise('duplicate', 'duplicate_config_status', [frame(status)]*2)
        self.exercise('early', 'telemetry_before_accepted_status', [frame(tele(0))])

    def test_watchdog_and_corruption(self):
        for key, value, code in [('mcu_fault_bits', 256, 'mcu_fault_reported'),
                                 ('mcu_boot_id', 8, 'telemetry_boot_id_mismatch'),
                                 ('last_accepted_command_sequence', 1, 'unexpected_command_ack'),
                                 ('estop_aux_active', 1, 'estop_aux_not_unknown')]:
            with self.subTest(key=key):
                self.exercise(key, code, [frame(status), frame(replace(tele(0), **{key: value}))])
        bad = bytearray(frame(status))
        bad[-2] ^= 1
        self.exercise('crc', 'crc_error', [bytes(bad)])

    def test_strict_postcheck(self):
        ok = 'finite_observation_window_elapsed'
        status_check(self.exercise('synthetic', ok), **binding)
        with self.assertRaisesRegex(ValueError, 'RX'):
            status_check(self.exercise('partial', ok, [frame(status), frame(tele(0))+b'x']), **binding)
        packets = [tele(0), tele(2)]
        out = self.exercise('gap', ok, [frame(status), *map(frame, packets)])
        status_check(out, **binding)
        obs = Observer((7, 4, H, 'a'*64, 'SIM_OR_SYNTHETIC'))
        obs.push(frame(packets[0]), 1, wire=True)
        with self.assertRaisesRegex(ValueError, 'GAP'):
            obs.push(frame(packets[1]), 40000001, wire=True)

    def test_record_binding(self):
        record = self.exercise('synthetic', 'finite_observation_window_elapsed')
        status_check(record, **binding)
        for k, v in [('boot', 8), ('reset', 5), ('sequence', 2), ('digest', '0'*64)]:
            with self.assertRaisesRegex(ValueError, 'CONFIG_STATUS'):
                status_check(record, **dict(binding, **{k: v}))
        for name, value in [('tx_counts', dict(record['tx_counts'], command=1)),
                            ('rx_counts', dict(record['rx_counts'], trailing_partial_bytes=1)),
                            ('invocation', dict(record['invocation'], a1_precondition_owner_confirmed=False))]:
            with self.assertRaises(ValueError):
                status_check(dict(record, **{name: value}), **binding)

    def test_blocked_parent(self):
        d = {'stage': 'UNCONFIGURED'}
        self.assertEqual(d['stage'], 'UNCONFIGURED')
        for owners, lock, retry in [((), None, False), (('other',), 'other', False),
                                    (('MOCK_U6', 'other'), 'MOCK_U6', False),
                                    (('MOCK_U6',), None, False), (('MOCK_U6',), 'MOCK_U6', True)]:
            reasons = blockers(d, fd_owners=owners, lock=lock, reconnect=retry)
            self.assertTrue({'EXCLUSIVITY', 'AUTHORITY', 'A1', 'HARD_PROTECTION', 'ISOLATION',
                             'ESTOP_UNKNOWN_OR_ACTIVE', 'LIFECYCLE', 'NO_BASELINE_OR_NEW_EPOCH'} <= set(reasons))
        remaining = blockers(d, fd_owners=('MOCK_U6',), lock='MOCK_U6', reconnect=False)
        self.assertNotIn('EXCLUSIVITY', remaining)
        self.assertIn('NO_LIVE_BINDING', remaining)

    def test_combined(self):
        from candidate import verify_record
        from copy import deepcopy
        valid = self.exercise('synthetic', 'finite_observation_window_elapsed')
        params = dict(binding, host_stamps_ns=(1, 20000001), source_sha256='a'*64)
        verify_record(valid, **params)
        for field, value in [('telemetry_sequence', 3), ('mcu_boot_id', 9),
                             ('reset_epoch', 5), ('mcu_monotonic_time_us', 1),
                             ('mcu_fault_bits', 256), ('estop_aux_active', 0),
                             ('delta_ticks', None)]:
            corrupted = deepcopy(valid)
            corrupted['counter_observations'][1][field] = value
            with self.assertRaises(ValueError):
                verify_record(corrupted, **params)
        for stamps in [(1,), (1, 1), (1, 200000001), (1, 2, 3)]:
            with self.assertRaises(ValueError):
                verify_record(valid, **dict(params, host_stamps_ns=stamps))
