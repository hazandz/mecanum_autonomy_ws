"""M3-B. Mô hình sự kiện rời rạc cô lập. Không gọi I/O, ROS hay backend thật."""
from collections import OrderedDict
from dataclasses import dataclass


@dataclass(frozen=True)
class Request:
    sequence: int
    op: str
    revision: int
    session: str = 'fixture'
    backend: int = 9


@dataclass(frozen=True)
class Ack:
    request: Request
    result: str
    revision: int


class FakeServer:
    """Ghim yêu cầu chờ trong cache. Một thao tác step mở cho mỗi phiên giả."""

    def __init__(self, *, reserve_close=False):
        # So sánh hai chính sách trong mô hình. Tổng số chỗ luôn là 8.
        self.reserve_close = reserve_close
        self.next_number = 1
        self.revision = 0
        self.cache = OrderedDict()
        self.queue = []
        self.opened = False
        self.fault = None
        self.received = []

    def fail(self, request, reason):
        self.fault = self.fault or reason
        self.opened = False
        self.cancel_open()
        return Ack(request, reason, self.revision)

    def cancel_open(self):
        for req in tuple(self.queue):
            if req.op == 'OPEN':
                self.queue.remove(req)
                self.cache[req.sequence] = Ack(req, 'CANCELLED', self.revision)

    def submit(self, req):
        self.received.append(req)
        n = req.sequence
        if req.session != 'fixture' or req.backend != 9:
            return Ack(req, 'FOREIGN', self.revision)
        if n in self.cache:
            old = self.cache[n]
            if req != old.request:
                return self.fail(req, 'CONFLICT')
            return old
        if n < self.next_number:
            return Ack(req, 'REPLAY', self.revision)
        if n > self.next_number:
            return self.fail(req, 'GAP')
        if len(self.cache) == 128:
            victim = next((k for k, v in self.cache.items() if v.result != 'QUEUED'), None)
            if victim is None:
                return self.fail(req, 'CACHE_FULL')
            del self.cache[victim]
        self.next_number += 1
        if req.op == 'INHIBIT':
            self.cancel_open()
            self.opened = False
        if req.op not in ('OPEN', 'INHIBIT', 'QUERY'):
            ack = Ack(req, 'BAD_OPERATION', self.revision)
        elif req.op != 'INHIBIT' and self.revision != req.revision:
            ack = Ack(req, 'REVISION', self.revision)
        elif req.op == 'OPEN' and (self.fault or any(
                r.op in ('OPEN', 'INHIBIT') for r in self.queue)):
            ack = Ack(req, 'BUSY', self.revision)
        elif self.reserve_close and req.op != 'INHIBIT' and len(self.queue) >= 7:
            # N đã tiêu thụ. QUERY thứ tám không được âm thầm loại khỏi queue.
            ack = Ack(req, 'BUSY', self.revision)
        elif len(self.queue) >= 8:
            ack = self.fail(req, 'QUEUE_FULL')
        else:
            self.queue.insert(0 if req.op == 'INHIBIT' else len(self.queue), req)
            ack = Ack(req, 'QUEUED', self.revision)
        self.cache[n] = ack
        return ack

    def dispatch(self):
        req = self.queue.pop(0)
        if req.op != 'QUERY':
            self.opened = req.op == 'OPEN'
            self.revision += 1
        ack = Ack(req, 'APPLIED', self.revision)
        self.cache[req.sequence] = ack
        return ack


class FakeWorker:
    """Một lần mở rồi đóng. Đồng hồ và lỗi writer là sự kiện giả, không ngủ."""

    def __init__(self, server, failures=()):
        self.server = server
        self.failures = set(failures)
        self.number = 1
        self.revision = 0
        self.unknown = False
        self.inflight = None
        self.close_request = None
        self.aborted = False
        self.armed = False
        self.confirmed = False
        self.drained = False
        self.errors = []
        self.trace = []
        self.deadline = None
        self.finished = False
        self.generation = 0
        self.state = 'IDLE'
        self.reservation = None
        self.sent_at = None
        self.open_deadline = None
        self.ack_times = []
        self.evidence_errors = []

    def outcome(self):
        return dict(control='CONFIRMED' if self.confirmed else 'UNCONFIRMED',
                    resources='DRAINED' if self.drained else 'NOT_DRAINED',
                    evidence=('FAILED' if self.evidence_errors else
                              'COMPLETE' if self.finished else 'PENDING'))

    def revoke(self):
        if not self.aborted:
            self.generation += 1
        self.aborted = True
        self.armed = False
        self.reservation = None
        if self.state == 'RESERVED':
            self.state = 'CANCELLED'

    def cancel(self, reason):
        self.revoke()
        self.errors.append(reason)

    def observe(self, event):
        self.trace.append(event)
        # Lỗi đầu vào là các sự kiện quan sát được. Không chờ writer trong model.
        mapped = {'CONTROL_REQUEST': 'QUEUE_FULL', 'FSYNC': 'WRITER_STALLED',
                  'MARKER': 'ENOSPC'}.get(event)
        failure = mapped if mapped in self.failures else event
        if failure not in self.failures:
            return True
        reason = 'WRITER_TIMEOUT' if failure == 'WRITER_STALLED' else failure
        if event != 'DRAIN':
            self.evidence_errors.append(reason)
        self.cancel(reason)
        return False

    def accept(self, ack, *, generation=None, arrived=None, processed=None):
        """Các mốc dùng cùng đồng hồ giả, đơn vị ns, hạn loại trừ."""
        if (self.finished or self.inflight is None or ack.result != 'APPLIED'
                or ack.request != self.inflight or type(generation) is not int
                or generation != self.generation):
            return False
        req = ack.request
        if req.op == 'OPEN' and self.aborted:
            return False
        valid = {req.revision + 1}
        if req.op == 'INHIBIT' and self.unknown:
            valid.add(req.revision + 2)
        if ack.revision not in valid:
            return False
        limit = self.open_deadline if req.op == 'OPEN' else self.deadline
        self.ack_times.append((generation, arrived, processed, limit))
        if (type(arrived) is not int or type(processed) is not int
                or not self.sent_at <= arrived <= processed < limit):
            self.cancel('ACK_TIME')
            return False
        self.revision = ack.revision
        self.inflight = None
        self.unknown = False
        self.state = 'APPLIED'
        self.armed = req.op == 'OPEN'
        self.confirmed = req.op == 'INHIBIT'
        self.observe('CONTROL_RESPONSE')
        self.observe('ACK_OBSERVED')
        return True

    def reserve(self, now=0, deadline=1_000_000_000):
        if self.aborted or self.inflight or self.armed or self.reservation:
            raise ValueError('Bước không thể mở')
        if type(now) is not int or type(deadline) is not int or not 0 <= now < deadline:
            raise ValueError('Hạn mở không hợp lệ')
        self.open_deadline = deadline
        self.reserved_at = now
        self.state = 'RESERVED'
        self.reservation = (self.generation, Request(self.number, 'OPEN', self.revision))
        return self.reservation

    def submit_open(self, ticket, now, fault=None):
        if self.aborted or self.state != 'RESERVED' or self.reservation != ticket:
            raise ValueError('Yêu cầu cũ hoặc đã hủy')
        if type(now) is not int or not self.reserved_at <= now < self.open_deadline:
            self.cancel('OPEN_TIME')
            return None
        if not self.observe('CONTROL_REQUEST'):
            return None
        _, req = ticket
        self.reservation = None
        self.inflight = req
        self.sent_at = now
        self.number += 1
        self.unknown = True
        self.state = 'MAY_HAVE_SENT'
        self.trace.append(self.state)
        if fault in ('LOST_REQUEST', 'THROW_BEFORE_DELIVERY'):
            self.cancel(fault)
            return None
        ack = self.server.submit(req)
        if fault == 'THROW_AFTER_DELIVERY':
            self.cancel(fault)
            return None
        if ack.result != 'QUEUED':
            self.cancel(ack.result)
            return None
        # Biết N đã được nhận, vẫn chưa biết mutation đã đổi revision chưa.
        self.state = 'QUEUED'
        if fault == 'CANCEL_QUEUED':
            self.cancel(fault)
            return None
        reply = self.server.dispatch()
        if fault == 'LOST_ACK':
            self.unknown = True
            self.cancel(fault)
        return reply

    def begin(self, fault=None, *, now=0, deadline=1_000_000_000):
        ticket = self.reserve(now, deadline)
        reply = self.submit_open(ticket, now, fault)
        if reply is not None and not self.aborted:
            if not self.accept(reply, generation=ticket[0], arrived=now, processed=now):
                self.cancel('BAD_ACK')
        return reply

    def close(self, now, deadline, *, lose_ack=False, arrived=None, processed=None):
        if self.finished:
            return 'CLOSE_CONFIRMED' if self.confirmed else 'CLOSE_UNCONFIRMED'
        if (type(now) is not int or type(deadline) is not int or now < 0
                or now < getattr(self, 'last_close', 0)
                or (self.sent_at is not None and now < self.sent_at)):
            raise ValueError('Đồng hồ đóng không hợp lệ')
        self.last_close = now
        self.revoke()
        if self.deadline is None:
            self.deadline = deadline
        if not self.confirmed and now < self.deadline:
            if self.close_request is None:
                self.close_request = Request(self.number, 'INHIBIT', self.revision)
                self.number += 1
                self.sent_at = now
            self.inflight = self.close_request
            self.trace.append('SUBMIT_INHIBIT')
            reply = self.server.submit(self.close_request)
            if reply.result == 'QUEUED':
                reply = self.server.dispatch()
            if not lose_ack:
                arrival = now if arrived is None else arrived
                done = arrival if processed is None else processed
                if reply.result != 'APPLIED':
                    self.cancel(reply.result)
                elif type(done) is not int or done < now:
                    self.cancel('ACK_TIME')
                elif not self.accept(reply, generation=self.generation,
                                     arrived=arrival, processed=done):
                    if not self.errors or self.errors[-1] != 'ACK_TIME':
                        self.cancel('BAD_ACK')
        if not self.confirmed and now < self.deadline and lose_ack:
            return 'WAITING'
        self.finished = True
        self.inflight = None
        self.drained = self.observe('DRAIN')
        for event in ('PRIMARY_ERROR', 'MARKER', 'FSYNC', 'WORKER_RESULT', 'SUPERVISOR_FILE'):
            self.observe(event)
        return 'CLOSE_CONFIRMED' if self.confirmed else 'CLOSE_UNCONFIRMED'
