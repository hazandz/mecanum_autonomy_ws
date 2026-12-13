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

    def __init__(self):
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

    def cancel(self, reason):
        self.aborted = True
        self.armed = False
        self.errors.append(reason)

    def observe(self, event):
        self.trace.append(event)
        # Lỗi đầu vào là các sự kiện quan sát được. Không chờ writer trong model.
        if event == 'CONTROL_REQUEST' and 'QUEUE_FULL' in self.failures:
            self.cancel('QUEUE_FULL')
            return False
        if event == 'FSYNC' and 'WRITER_STALLED' in self.failures:
            self.cancel('WRITER_TIMEOUT')
            return False
        if event == 'MARKER' and 'ENOSPC' in self.failures:
            self.cancel('ENOSPC')
            return False
        if event in self.failures:
            self.cancel(event)
            return False
        return True

    def accept(self, ack):
        if self.finished or ack.result != 'APPLIED' or ack.request != self.inflight:
            return False
        req = ack.request
        if req.op == 'OPEN' and self.aborted:
            return False
        valid = {req.revision + 1}
        if req.op == 'INHIBIT' and self.unknown:
            valid.add(req.revision + 2)
        if ack.revision not in valid:
            return False
        self.revision = ack.revision
        self.inflight = None
        self.unknown = False
        self.armed = req.op == 'OPEN'
        self.confirmed = req.op == 'INHIBIT'
        self.observe('CONTROL_RESPONSE')
        self.observe('ACK_OBSERVED')
        return True

    def begin(self, fault=None):
        if self.aborted or self.inflight or self.armed:
            raise ValueError('Bước không thể mở')
        req = Request(self.number, 'OPEN', self.revision)
        if not self.observe('CONTROL_REQUEST'):
            return
        self.inflight = req
        self.number += 1
        self.unknown = True
        if fault == 'LOST_REQUEST':
            self.cancel(fault)
            return
        ack = self.server.submit(req)
        if ack.result != 'QUEUED':
            self.cancel(ack.result)
            return
        self.unknown = False
        if fault == 'CANCEL_QUEUED':
            self.cancel(fault)
            return
        reply = self.server.dispatch()
        if fault == 'LOST_ACK':
            self.unknown = True
            self.cancel(fault)
            return reply
        if not self.accept(reply):
            self.cancel('BAD_ACK')
        return reply

    def close(self, now, deadline, *, lose_ack=False):
        if self.finished:
            return 'CLOSE_CONFIRMED' if self.confirmed else 'CLOSE_UNCONFIRMED'
        self.aborted = True
        self.armed = False
        if self.deadline is None:
            self.deadline = deadline
        if not self.confirmed and now < self.deadline:
            if self.close_request is None:
                self.close_request = Request(self.number, 'INHIBIT', self.revision)
                self.number += 1
            self.inflight = self.close_request
            self.trace.append('SUBMIT_INHIBIT')
            reply = self.server.submit(self.close_request)
            if reply.result == 'QUEUED':
                reply = self.server.dispatch()
            if not lose_ack and not self.accept(reply):
                self.cancel(reply.result)
        if not self.confirmed and now < self.deadline and lose_ack:
            return 'WAITING'
        self.finished = True
        self.inflight = None
        self.drained = self.observe('DRAIN')
        for event in ('PRIMARY_ERROR', 'MARKER', 'FSYNC', 'WORKER_RESULT', 'SUPERVISOR_FILE'):
            self.observe(event)
        return 'CLOSE_CONFIRMED' if self.confirmed else 'CLOSE_UNCONFIRMED'
