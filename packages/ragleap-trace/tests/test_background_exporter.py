"""Threading regressions for the opt-in wrapper, with inert exporters only."""

import threading
import time

import pytest

from ragleap_trace import BackgroundExporter, InMemoryExporter, Tracer


class BlockFirst:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.seen = []
        self.closed = 0

    def export(self, span):
        self.seen.append(span["name"])
        if len(self.seen) == 1:
            self.started.set()
            self.release.wait()

    def close(self):
        self.closed += 1


@pytest.mark.parametrize(
    ("policy", "expected"),
    [("drop_newest", ["first", "a", "b"]), ("drop_oldest", ["first", "b", "c"])],
)
def test_nonblocking_overflow_order_and_counters(policy, expected):
    sink = BlockFirst()
    bg = BackgroundExporter(sink, capacity=2, overflow=policy)
    producer_done = threading.Event()
    producer = None
    try:
        bg.export({"name": "first"})
        assert sink.started.wait(2)

        def produce():
            for name in ("a", "b", "c"):
                bg.export({"name": name})
            producer_done.set()

        producer = threading.Thread(target=produce)
        producer.start()
        assert producer_done.wait(2), "producer must not wait for the blocked sink"
        assert bg.stats["pending"] == 2
        assert bg.stats["in_flight"] == 1
        assert bg.stats["overflow_dropped"] == bg.dropped == 1
        assert bg.flush(0) is False
    finally:
        sink.release.set()
        if producer:
            producer.join(2)
        assert bg.close(2)
    assert sink.seen == expected
    assert sink.closed == 1
    assert bg.stats["exported"] == 3
    assert bg.stats["pending"] == bg.stats["in_flight"] == 0
    assert not bg.worker_alive


def test_close_timeout_stops_admission_and_retry_drains():
    sink = BlockFirst()
    bg = BackgroundExporter(sink, capacity=1)
    try:
        bg.export({"name": "first"})
        assert sink.started.wait(2)
        bg.export({"name": "queued"})
        before = time.monotonic()
        assert bg.close(0.02) is False
        assert time.monotonic() - before < 1
        assert bg.worker_alive
        bg.export({"name": "after-close"})
        assert bg.stats["closed_dropped"] == 1
        assert bg.flush(0) is False
    finally:
        sink.release.set()
        assert bg.close(2)
    assert sink.seen == ["first", "queued"]
    assert bg.close(0)
    assert sink.closed == 1
    assert not bg.worker_alive


def test_delegate_close_is_part_of_deadline_and_runs_once():
    started = threading.Event()
    release = threading.Event()
    close_calls = []

    class Sink:
        def export(self, span):
            pass

        def close(self):
            close_calls.append(threading.get_ident())
            started.set()
            release.wait()
            raise RuntimeError("opaque")

    bg = BackgroundExporter(Sink())
    try:
        bg.export({"name": "a"})
        assert bg.flush(2)
        assert bg.close(0) is False
        assert started.wait(2)
        assert bg.close(0.02) is False
        assert bg.flush(0), "all exports settled even if delegate close is blocked"
        assert bg.worker_alive
    finally:
        release.set()
        assert bg.close(2)
    assert len(close_calls) == 1
    assert close_calls[0] != threading.get_ident()
    assert bg.stats["close_failures"] == 1
    assert bg.close(0) and not bg.worker_alive


def test_export_failure_and_system_exit_counted_worker_continues():
    seen = []

    class Sink:
        def export(self, span):
            if span["name"] == "broken":
                raise RuntimeError("opaque")
            if span["name"] == "exit":
                raise SystemExit("opaque")
            seen.append(span["name"])

    bg = BackgroundExporter(Sink())
    tracer = Tracer([bg])
    try:
        for name in ("broken", "exit", "good"):
            tracer.record(name)
        assert bg.flush(2)
        assert seen == ["good"]
        assert bg.stats["failed"] == bg.dropped == 2
        assert bg.stats["exported"] == 1
        assert tracer.dropped == 0  # async errors are counted by the wrapper
    finally:
        assert bg.close(2)


def test_snapshot_not_mutated_by_later_exporter_or_caller():
    sink = BlockFirst()
    background = BackgroundExporter(sink)
    seen = []
    try:
        background.export({"name": "first"})
        assert sink.started.wait(2)
        # Capture the actual pending record when it reaches the delegate.
        original = sink.export

        def capture(record):
            seen.append(record)
            original(record)

        sink.export = capture

        class LaterExporter:
            def export(self, record):
                record["name"] = "mutated"
                record["attributes"]["n"] = 99

        tracer = Tracer([background, LaterExporter()])
        tracer.record("original", n=1)
    finally:
        sink.release.set()
        assert background.close(2)
    assert seen[0]["name"] == "original"
    assert seen[0]["attributes"] == {"n": 1}


def test_concurrent_producers_account_for_every_record():
    sink = BlockFirst()
    bg = BackgroundExporter(sink, capacity=7, overflow="drop_oldest")
    threads = []
    try:
        bg.export({"name": "first"})
        assert sink.started.wait(2)
        for task in range(4):
            def produce(task=task):
                for n in range(50):
                    bg.export({"name": f"{task}-{n}"})
            threads.append(threading.Thread(target=produce))
            threads[-1].start()
        for thread in threads:
            thread.join(2)
            assert not thread.is_alive()
        assert bg.stats["pending"] == 7
        assert bg.stats["overflow_dropped"] == 193
    finally:
        sink.release.set()
        for thread in threads:
            thread.join(2)
        assert bg.close(2)
    assert bg.stats["exported"] == 8
    assert bg.stats["exported"] + bg.dropped == 201
    assert len(set(sink.seen)) == 8
    assert not bg.worker_alive


def test_flush_snapshot_does_not_wait_for_later_blocked_export():
    first_started, first_release = threading.Event(), threading.Event()
    second_started, second_release = threading.Event(), threading.Event()

    class Sink:
        def export(self, span):
            if span["name"] == "first":
                first_started.set()
                first_release.wait()
            else:
                second_started.set()
                second_release.wait()

    bg = BackgroundExporter(Sink())
    result = []
    waiter = None
    entered = threading.Event()
    try:
        bg.export({"name": "first"})
        assert first_started.wait(2)
        # Signal precisely when the flush has taken its cutoff under the lock.
        original_wait = bg._condition.wait_for

        def wait(predicate, timeout=None):
            if threading.current_thread() is waiter:
                entered.set()
            return original_wait(predicate, timeout)

        bg._condition.wait_for = wait
        waiter = threading.Thread(target=lambda: result.append(bg.flush(2)))
        waiter.start()
        assert entered.wait(2)
        bg.export({"name": "later"})
        first_release.set()
        assert second_started.wait(2)
        waiter.join(1)
        assert result == [True]
        assert not bg.flush(0)
    finally:
        first_release.set()
        second_release.set()
        if waiter:
            waiter.join(2)
        assert bg.close(2)


def test_reentrant_close_and_flush_do_not_self_join():
    results = []
    ready = threading.Event()

    class Sink:
        def export(self, span):
            results.extend([bg.flush(5), bg.close(5)])
            ready.set()

    bg = BackgroundExporter(Sink())
    try:
        bg.export({"name": "a"})
        assert ready.wait(2)
        assert results == [False, False]
    finally:
        assert bg.close(2)
    assert not bg.worker_alive


def test_synchronous_exporter_still_immediate():
    sink = InMemoryExporter()
    tracer = Tracer([sink])
    tracer.record("synchronous")
    assert sink.spans[0]["name"] == "synchronous"


@pytest.mark.parametrize("capacity", [0, -1, True, 1.5, "1"])
def test_capacity_validation(capacity):
    with pytest.raises(ValueError):
        BackgroundExporter(InMemoryExporter(), capacity=capacity)


def test_overflow_validation_does_not_start_worker():
    with pytest.raises(ValueError):
        BackgroundExporter(InMemoryExporter(), overflow="wait")


@pytest.mark.parametrize("timeout", [-1, float("nan"), float("inf"), True, None, 1e300])
def test_timeout_validation_does_not_close_wrapper(timeout):
    sink = InMemoryExporter()
    bg = BackgroundExporter(sink)
    try:
        with pytest.raises(ValueError):
            bg.flush(timeout)
        with pytest.raises(ValueError):
            bg.close(timeout)
        bg.export({"name": "still-open"})
        assert bg.flush(2)
        assert sink.spans[0]["name"] == "still-open"
    finally:
        assert bg.close(2)


def test_multiple_close_callers_share_one_worker_and_one_delegate_close():
    sink = BlockFirst()
    bg = BackgroundExporter(sink)
    results = []
    closers = []
    gate = threading.Barrier(4)
    try:
        bg.export({"name": "first"})
        assert sink.started.wait(2)

        def close():
            gate.wait(timeout=2)
            results.append(bg.close(0.02))

        for _ in range(3):
            thread = threading.Thread(target=close)
            thread.start()
            closers.append(thread)
        gate.wait(timeout=2)
        for thread in closers:
            thread.join(2)
            assert not thread.is_alive()
        assert results == [False, False, False]
        assert bg.worker_alive
        assert sink.closed == 0
        bg.export({"name": "rejected"})
        assert bg.stats["closed_dropped"] == 1
    finally:
        sink.release.set()
        for thread in closers:
            thread.join(2)
        assert bg.close(2)
    assert bg.close(0)
    assert sink.closed == 1
    assert sink.seen == ["first"]
    assert not bg.worker_alive
