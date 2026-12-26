"""Các đối chứng M3-B chỉ áp dụng cho mô hình giả lập rời rạc."""
import unittest
from dataclasses import replace

from b23_m3_transaction_model import FakeServer, FakeWorker, Request


class TestClose(unittest.TestCase):
    def test_before_send(self):
        server = FakeServer()
        worker = FakeWorker(server, {'CONTROL_REQUEST', 'MARKER', 'WORKER_RESULT'})
        worker.begin()
        self.assertEqual(worker.close(1, 10), 'CLOSE_CONFIRMED')
        self.assertEqual(server.received, [Request(1, 'INHIBIT', 0)])
        self.assertEqual(worker.errors, ['CONTROL_REQUEST', 'MARKER', 'WORKER_RESULT'])

    def test_writer_faults(self):
        for event in ('CONTROL_RESPONSE', 'ACK_OBSERVED', 'MARKER', 'FSYNC',
                      'PRIMARY_ERROR', 'WORKER_RESULT', 'SUPERVISOR_FILE', 'DRAIN'):
            with self.subTest(event=event):
                server = FakeServer()
                worker = FakeWorker(server, {event})
                worker.begin()
                self.assertEqual(worker.revision, 1)
                self.assertEqual(worker.close(1, 10), 'CLOSE_CONFIRMED')
                self.assertFalse(worker.armed or server.opened)
                self.assertEqual(worker.errors[0], event)
                self.assertEqual(worker.drained, event != 'DRAIN')
                self.assertLess(worker.trace.index('SUBMIT_INHIBIT'), worker.trace.index('MARKER'))
                self.assertEqual(server.received[-1], Request(2, 'INHIBIT', 1))

    def test_lost_request_or_ack(self):
        for fault, expected in [('LOST_REQUEST', 'CLOSE_UNCONFIRMED'),
                                ('LOST_ACK', 'CLOSE_CONFIRMED')]:
            server = FakeServer()
            worker = FakeWorker(server)
            late = worker.begin(fault)
            self.assertEqual(worker.close(2, 10), expected)
            self.assertEqual(server.received[-1], Request(2, 'INHIBIT', 0))
            self.assertEqual(worker.errors[0], fault)
            if late:
                self.assertFalse(worker.accept(late))
                self.assertEqual(worker.revision, 2)
            else:
                self.assertEqual(server.fault, 'GAP')
            self.assertFalse(server.opened or worker.armed)

    def test_cancel_before_dispatch(self):
        server = FakeServer()
        worker = FakeWorker(server)
        worker.begin('CANCEL_QUEUED')
        self.assertEqual(worker.close(2, 10), 'CLOSE_CONFIRMED')
        self.assertEqual(server.submit(server.received[0]).result, 'CANCELLED')
        self.assertFalse(server.queue or server.opened)

    def test_lost_close_ack(self):
        server = FakeServer()
        worker = FakeWorker(server)
        worker.begin()
        self.assertEqual(worker.close(1, 10, lose_ack=True), 'WAITING')
        self.assertFalse(worker.confirmed)
        self.assertEqual(worker.close(2, 999), 'CLOSE_CONFIRMED')
        self.assertEqual(server.received[-1], server.received[-2])
        self.assertEqual(server.revision, 2)
        self.assertEqual(worker.deadline, 10)

    def test_expired_reply(self):
        server = FakeServer()
        worker = FakeWorker(server)
        worker.begin()
        worker.close(1, 10, lose_ack=True)
        self.assertEqual(worker.close(10, 999), 'CLOSE_UNCONFIRMED')
        self.assertEqual(len(server.received), 2)
        self.assertFalse(worker.confirmed)

        self.assertFalse(worker.accept(server.cache[2]))
        self.assertEqual(worker.close(11, 999), 'CLOSE_UNCONFIRMED')

    def test_multiple_faults(self):
        server = FakeServer()
        worker = FakeWorker(server, {'QUEUE_FULL', 'ENOSPC', 'WRITER_STALLED'})
        worker.begin()
        self.assertEqual(worker.close(1, 10), 'CLOSE_CONFIRMED')
        self.assertEqual(worker.errors, ['QUEUE_FULL', 'ENOSPC', 'WRITER_TIMEOUT'])
        self.assertTrue(worker.drained)
        self.assertFalse(worker.armed)

    def test_ack_binding(self):
        server = FakeServer()
        worker = FakeWorker(server)
        worker.begin()
        worker.close(1, 10, lose_ack=True)
        ack = server.cache[2]
        for other in (replace(ack, revision=3), replace(ack, result='QUEUED'),
                      replace(ack, request=replace(ack.request, session='old')),
                      replace(ack, request=replace(ack.request, backend=11))):
            self.assertFalse(worker.accept(other, generation=worker.generation,
                                           arrived=2, processed=2))
            self.assertFalse(worker.confirmed)
        self.assertTrue(worker.accept(ack, generation=worker.generation,
                                      arrived=2, processed=2))
        self.assertTrue(worker.confirmed)


class TestFakeQueue(unittest.TestCase):
    def test_full_with_open(self):
        server = FakeServer()
        for i in range(1, 9):
            server.submit(Request(i, 'OPEN' if i == 1 else 'QUERY', 0))
        self.assertEqual(server.submit(Request(9, 'INHIBIT', 0)).result, 'QUEUED')
        self.assertEqual(server.dispatch().request.op, 'INHIBIT')
        self.assertEqual(server.cache[1].result, 'CANCELLED')
        self.assertFalse(server.opened)

    def test_no_room(self):
        server = FakeServer()
        for i in range(1, 9):
            server.submit(Request(i, 'QUERY', 0))
        self.assertEqual(server.submit(Request(9, 'INHIBIT', 0)).result, 'QUEUE_FULL')
        self.assertEqual(server.fault, 'QUEUE_FULL')

    def test_pending_survives_cache_pressure(self):
        server = FakeServer()
        server.submit(Request(1, 'OPEN', 0))
        for i in range(2, 130):
            self.assertEqual(server.submit(Request(i, 'OPEN', 0)).result, 'BUSY')
        self.assertEqual(len(server.cache), 128)
        self.assertEqual(server.dispatch().request.sequence, 1)
        self.assertEqual(server.submit(Request(2, 'OPEN', 0)).result, 'REPLAY')

    def test_conflict(self):
        server = FakeServer()
        server.submit(Request(1, 'OPEN', 0))
        self.assertEqual(server.submit(Request(1, 'INHIBIT', 0)).result, 'CONFLICT')
        self.assertFalse(server.queue or server.opened)


class TestTransactionBoundaries(unittest.TestCase):
    def test_unsent_reservation_cannot_escape_after_cancel(self):
        s = FakeServer()
        w = FakeWorker(s)
        ticket = w.reserve(1, 10)
        self.assertEqual(w.state, 'RESERVED')
        w.cancel('CANCEL')
        self.assertEqual(w.generation, ticket[0] + 1)
        with self.assertRaises(ValueError):
            w.submit_open(ticket, 2)
        self.assertEqual(w.close(2, 10), 'CLOSE_CONFIRMED')
        self.assertEqual(s.received, [Request(1, 'INHIBIT', 0)])

    def test_ambiguous_delivery_freezes_number(self):
        for why, confirmed in [('THROW_BEFORE_DELIVERY', False),
                               ('THROW_AFTER_DELIVERY', True)]:
            with self.subTest(why=why):
                s = FakeServer()
                w = FakeWorker(s)
                w.begin(why)
                self.assertEqual(w.state, 'MAY_HAVE_SENT')
                self.assertEqual(w.inflight, Request(1, 'OPEN', 0))
                self.assertEqual(w.errors, [why])
                w.close(1, 10)
                self.assertEqual(s.received[-1], Request(2, 'INHIBIT', 0))
                self.assertEqual(w.confirmed, confirmed)
                self.assertFalse(w.armed or s.opened)
                if confirmed:
                    self.assertEqual(s.cache[1].result, 'CANCELLED')
                else:
                    self.assertEqual(s.fault, 'GAP')

    def test_queued_then_cancel_between_dispatch_and_ack(self):
        s = FakeServer()
        w = FakeWorker(s)
        ticket = w.reserve(1, 10)
        ack = w.submit_open(ticket, 2)
        self.assertEqual(w.state, 'QUEUED')
        self.assertFalse(w.accept(ack, generation=99, arrived=3, processed=4))
        w.cancel('ABORT')
        self.assertFalse(w.accept(ack, generation=ticket[0], arrived=3, processed=4))
        self.assertFalse(w.armed)
        self.assertEqual(w.close(5, 10), 'CLOSE_CONFIRMED')
        self.assertEqual(s.revision, 2)
        self.assertFalse(s.opened)

    def test_open_ack_clock(self):
        for arrived, done, valid in [(9, 9, True), (9, 10, False), (10, 10, False),
                                     (11, 11, False), (8, 7, False), (1, 3, False)]:
            with self.subTest(arrived=arrived, done=done):
                w = FakeWorker(FakeServer())
                ticket = w.reserve(1, 10)
                reply = w.submit_open(ticket, 2)
                self.assertEqual(w.accept(reply, generation=ticket[0], arrived=arrived,
                                          processed=done), valid)
                self.assertEqual(w.armed, valid)
                if not valid:
                    self.assertTrue(w.aborted)
                    self.assertEqual(w.errors[0], 'ACK_TIME')

    def test_close_ack_clock_and_absolute_deadline(self):
        for arrived, processed, ok in [(9, 9, True), (9, 10, False),
                                       (10, 10, False), (11, 11, False), (6, 5, False)]:
            with self.subTest(arrived=arrived, processed=processed):
                s = FakeServer()
                w = FakeWorker(s)
                w.begin()
                self.assertEqual(w.close(1, 10, lose_ack=True), 'WAITING')
                self.assertFalse(w.accept(s.cache[2], generation=0, arrived=2, processed=2))
                w.close(3, 100, arrived=arrived, processed=processed)
                self.assertEqual(w.confirmed, ok)
                self.assertEqual(w.deadline, 10)
                self.assertEqual(w.ack_times[-1], (1, arrived, processed, 10))
                self.assertEqual(s.revision, 2)
                self.assertFalse(w.armed or s.opened)

    def test_reserve_one_slot_without_evicting_queries(self):
        s = FakeServer(reserve_close=True)
        queries = [Request(n, 'QUERY', 0) for n in range(1, 9)]
        for q in queries[:7]:
            self.assertEqual(s.submit(q).result, 'QUEUED')
        self.assertEqual(s.submit(queries[-1]).result, 'BUSY')
        self.assertEqual(s.submit(queries[-1]).result, 'BUSY')
        self.assertEqual(s.submit(Request(9, 'INHIBIT', 0)).result, 'QUEUED')
        self.assertEqual(len(s.queue), 8)
        self.assertEqual(s.dispatch().request.op, 'INHIBIT')
        self.assertEqual(s.queue, queries[:7])
        self.assertEqual(s.next_number, 10)

    def test_outcomes_are_independent(self):
        for faults, resource, evidence in [
                ((), 'DRAINED', 'COMPLETE'),
                (('DRAIN',), 'NOT_DRAINED', 'COMPLETE'),
                (('ENOSPC',), 'DRAINED', 'FAILED'),
                (('DRAIN', 'ENOSPC', 'WRITER_STALLED'), 'NOT_DRAINED', 'FAILED')]:
            with self.subTest(faults=faults):
                w = FakeWorker(FakeServer(), faults)
                w.begin()
                w.close(1, 10)
                self.assertEqual(w.outcome(), dict(control='CONFIRMED', resources=resource,
                                                   evidence=evidence))
                if faults:
                    self.assertEqual(w.errors[0], faults[0])
        w = FakeWorker(FakeServer())
        w.begin('LOST_REQUEST')
        w.close(1, 10)
        self.assertEqual(w.outcome()['control'], 'UNCONFIRMED')
