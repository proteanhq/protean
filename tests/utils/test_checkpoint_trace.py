# The recorder stays inactive until a process-wide `capture()` context starts.
# On the normal path, the subscription makes one boolean read per tick. The
# tests in `tests/subscription` cover the subscription's calls through
# `_gap_safe_batch`.

import threading

import pytest

from protean.utils import checkpoint_trace

pytestmark = pytest.mark.no_test_domain


def test_inactive_by_default():
    assert checkpoint_trace.is_active() is False


def test_record_is_a_noop_when_inactive():
    checkpoint_trace.record(cursor=0, present=[1], abandoned=[], safe=1)
    assert checkpoint_trace.is_active() is False


def test_capture_activates_collects_and_restores():
    assert checkpoint_trace.is_active() is False
    with checkpoint_trace.capture() as events:
        assert checkpoint_trace.is_active() is True
        checkpoint_trace.record(cursor=0, present=[1, 3], abandoned=[], safe=1)
        checkpoint_trace.record(cursor=1, present=[3], abandoned=[2], safe=3)
    assert checkpoint_trace.is_active() is False
    assert events == [
        {"cursor": 0, "present": [1, 3], "abandoned": [], "safe": 1},
        {"cursor": 1, "present": [3], "abandoned": [2], "safe": 3},
    ]


def test_record_sorts_and_copies_position_lists():
    # The recorder sorts the lists, so the recorded order does not depend on the
    # caller's set order. It copies them, so a later change to the caller's list
    # cannot reach the recorded event.
    caller_present = [3, 1]
    caller_abandoned = [2]
    with checkpoint_trace.capture() as events:
        checkpoint_trace.record(
            cursor=0, present=caller_present, abandoned=caller_abandoned, safe=1
        )
        caller_present.append(99)
        caller_abandoned.append(88)
    assert events == [{"cursor": 0, "present": [1, 3], "abandoned": [2], "safe": 1}]


def test_capture_restores_even_on_error():
    with pytest.raises(RuntimeError):
        with checkpoint_trace.capture():
            assert checkpoint_trace.is_active() is True
            raise RuntimeError("boom")
    assert checkpoint_trace.is_active() is False


def test_nested_captures_do_not_leak():
    with checkpoint_trace.capture() as outer:
        checkpoint_trace.record(cursor=0, present=[1], abandoned=[], safe=1)
        with checkpoint_trace.capture() as inner:
            checkpoint_trace.record(cursor=1, present=[2], abandoned=[], safe=2)
        assert inner == [{"cursor": 1, "present": [2], "abandoned": [], "safe": 2}]
        assert checkpoint_trace.is_active() is True
        checkpoint_trace.record(cursor=2, present=[3], abandoned=[], safe=3)
    assert [e["safe"] for e in outer] == [1, 3]
    assert checkpoint_trace.is_active() is False


class _CaptureEndsOnAcquire:
    """Stand in for the recorder's lock and end the capture when `record()` takes it.

    This reproduces a `capture()` exit that races `record()`.
    """

    def __enter__(self) -> None:
        checkpoint_trace._events = None

    def __exit__(self, *exc_info: object) -> None:
        return None


def test_record_drops_the_event_when_the_capture_ends_before_the_lock(monkeypatch):
    log: list = []
    monkeypatch.setattr(checkpoint_trace, "_events", log)
    monkeypatch.setattr(checkpoint_trace, "_lock", _CaptureEndsOnAcquire())

    checkpoint_trace.record(cursor=0, present=[1], abandoned=[], safe=1)

    assert log == []
    assert checkpoint_trace.is_active() is False


def test_record_is_thread_safe_under_contention():
    # The recorder guards the shared log with a lock, as `occ_trace` does. No
    # concurrent driver exists yet. The lock keeps a future concurrent driver
    # from dropping events.
    with checkpoint_trace.capture() as events:

        def worker(n: int) -> None:
            checkpoint_trace.record(cursor=n, present=[n], abandoned=[], safe=n)

        # A daemon thread that never returns cannot keep the pytest process
        # running. The assertion below catches it.
        threads = [
            threading.Thread(target=worker, args=(i,), daemon=True) for i in range(50)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not any(thread.is_alive() for thread in threads), "a worker hung"
    assert len(events) == 50
    assert {e["cursor"] for e in events} == set(range(50))
