"""Bridge offline thử nghiệm tới ReceiptGate C++; không là plugin Gazebo."""
import ctypes as C
from pathlib import Path

class NativeGate:
    def __init__(self):
        self.lib = C.CDLL(str(Path(__file__).resolve().parents[4] / '_b23/m1/receipt-gate-bridge.so'))
        lib = self.lib
        lib.m1_gate_create.restype = C.c_void_p
        lib.m1_gate_destroy.argtypes = [C.c_void_p]
        lib.m1_gate_enqueue.argtypes = [C.c_void_p, C.c_uint8, C.c_uint64, C.c_uint64,
            C.c_int64, C.c_int64, C.c_uint64, C.c_char_p, C.c_double, C.c_double, C.c_double]
        lib.m1_gate_enqueue.restype = C.c_int
        lib.m1_gate_consume.argtypes = [C.c_void_p, C.c_int64, C.c_int64, C.POINTER(C.c_uint64)]
        lib.m1_gate_consume.restype = C.c_int
        lib.m1_gate_bind.argtypes = [C.c_void_p, C.c_uint64, C.c_char_p, C.c_int64, C.c_int64, C.c_int64]
        lib.m1_gate_bind.restype = C.c_int
        lib.m1_gate_admit.argtypes = [C.c_void_p, C.POINTER(C.c_uint8), C.c_int64, C.c_int64]
        lib.m1_gate_admit.restype = C.c_int
        lib.m1_gate_inhibit.argtypes = [C.c_void_p]
        for name in ('m1_gate_faulted', 'm1_gate_empty', 'm1_gate_pending'):
            getattr(lib, name).argtypes = [C.c_void_p]
            getattr(lib, name).restype = C.c_int
        lib.m1_gate_watchdog.argtypes = [C.c_void_p, C.c_int64]
        lib.m1_gate_watchdog.restype = C.c_int
        lib.m1_gate_reason.argtypes = [C.c_void_p]
        lib.m1_gate_reason.restype = C.c_char_p
        self.ptr = lib.m1_gate_create()
        assert self.ptr
        self.trace = []
    def close(self):
        if self.ptr:
            self.lib.m1_gate_destroy(self.ptr)
            self.ptr = None
    def enqueue(self, msg, now):
        assert msg.final_publisher_instance_id == 55 and msg.header.frame_id == 'base_link'
        assert (msg.episode_generation, msg.reset_epoch, msg.runtime_generation) == (1, 2, 3)
        assert msg.source in (1, 4)
        assert msg.source_instance_id == (44 if msg.source == 4 else 33)
        stamp = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
        t = msg.final_command
        assert (t.linear.z, t.angular.x, t.angular.y) == (0.0, 0.0, 0.0)
        okay = self.lib.m1_gate_enqueue(self.ptr, msg.source, msg.sequence,
            msg.final_publish_sequence, stamp, now, msg.step_index,
            msg.transition_id.encode(), t.linear.x, t.linear.y, t.angular.z)
        self.trace.append(('enqueue', now, msg.final_publish_sequence, msg.source, msg.sequence, okay))
        return okay
    def consume(self, ros, steady):
        key = C.c_uint64()
        disposition = self.lib.m1_gate_consume(self.ptr, ros, steady, C.byref(key))
        self.trace.append(('consume', steady, disposition, key.value))
        return disposition, key.value
    def bind(self, step, transition, barrier, ros, steady):
        okay = self.lib.m1_gate_bind(self.ptr, step, transition.encode(), barrier, ros, steady)
        self.trace.append(('bind', steady, step, okay))
        return okay
    def admit(self, token, ros, steady):
        assert len(token) == 16
        raw = (C.c_uint8 * 16).from_buffer_copy(token)
        okay = self.lib.m1_gate_admit(self.ptr, raw, ros, steady)
        self.trace.append(('admit', steady, ros, token.hex(), okay))
        return okay
    def reason(self):
        return self.lib.m1_gate_reason(self.ptr).decode()
    def inhibit(self, steady):
        self.lib.m1_gate_inhibit(self.ptr)
        self.trace.append(('inhibit', steady, self.lib.m1_gate_faulted(self.ptr),
                           self.lib.m1_gate_empty(self.ptr), self.lib.m1_gate_pending(self.ptr)))
        assert self.lib.m1_gate_faulted(self.ptr)
        assert self.lib.m1_gate_empty(self.ptr) and not self.lib.m1_gate_pending(self.ptr)
