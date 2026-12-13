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
            self.assertFalse(worker.accept(other))
            self.assertFalse(worker.confirmed)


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
