"""Kiểm cache cặp reset và ranh giới vô hiệu hóa producer."""
import threading
import time
from types import SimpleNamespace

import pytest
from mecanum_nav_rl.runtime_simulation import b23_runner


class Ingress:
    def __init__(self):
        self.lock = threading.RLock()
        self.retention = object()
        self.view = object()

    def is_physics_retention_token_current(self, token):
        return self.retention is token

    def is_reset_scan_view_current(self, view):
        return self.view is view


def pair(iteration):
    return SimpleNamespace(iteration=iteration, stamp_ns=iteration * 10,
                           oracle_received_steady_ns=20, backend_received_steady_ns=20)


def select(ingress, cache, *, check=lambda: None, deadline=None):
    return b23_runner.reset_reuse_cached_pair(
        ingress, cache, last=1, scan_received_ns=10, now_ns=time.monotonic_ns,
        check=check, deadline_ns=(time.monotonic_ns() + 1_000_000_000
                                  if deadline is None else deadline))


def test_reuse_next_committed_pair_while_producer_holds_lock():
    ingress = Ingress()
    item = pair(2)
    cache = (item, ingress.retention)
    held, release = threading.Event(), threading.Event()

    def producer():
        with ingress.lock:
            held.set()
            assert release.wait(1)

    thread = threading.Thread(target=producer)
    thread.start()
    assert held.wait(1)
    try:
        assert select(ingress, cache) is item
        assert not release.is_set()
    finally:
        release.set()
        thread.join(1)
    assert not thread.is_alive()


@pytest.mark.parametrize('invalid', ['retention', 'gap', 'pre_scan'])
def test_reuse_invalidated_or_ineligible_falls_back(invalid):
    ingress = Ingress()
    item = pair(2)
    cache = (item, ingress.retention)
    if invalid == 'retention':
        ingress.retention = object()
    if invalid == 'gap':
        item.iteration = 3
    if invalid == 'pre_scan':
        item.oracle_received_steady_ns = 9
    assert select(ingress, cache) is None


def test_reuse_invalidation_during_check_discards_candidate():
    ingress = Ingress()
    cache = (pair(2), ingress.retention)

    def check():
        ingress.retention = object()

    assert select(ingress, cache, check=check) is None


def test_reuse_keeps_check_failure_and_deadline():
    ingress = Ingress()
    cache = (pair(2), ingress.retention)

    def fault():
        raise RuntimeError('worker fault')

    with pytest.raises(RuntimeError, match='worker fault'):
        select(ingress, cache, check=fault)
    with pytest.raises(TimeoutError):
        select(ingress, cache, deadline=0)


def test_reuse_propagates_cancellation():
    import asyncio
    ingress = Ingress()
    cache = (pair(2), ingress.retention)

    def cancelled():
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        select(ingress, cache, check=cancelled)
