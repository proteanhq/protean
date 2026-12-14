# The adapters' calls into the recorder have their own tests against the real
# Memory and SQLAlchemy commit paths.

import threading

import pytest

from protean.utils import occ_trace

# These tests never touch a domain, so they skip the autouse ``test_domain``
# fixture.
pytestmark = pytest.mark.no_test_domain


def test_inactive_by_default():
    assert occ_trace.is_active() is False


def test_record_returns_before_taking_the_lock_when_inactive(monkeypatch):
    monkeypatch.setattr(occ_trace, "_lock", None)

    occ_trace.record(
        stream="s", writer="w", base=0, outcome="committed", version_after=1
    )
    assert occ_trace.is_active() is False


def test_capture_activates_collects_and_restores():
    assert occ_trace.is_active() is False
    with occ_trace.capture() as events:
        assert occ_trace.is_active() is True
        occ_trace.record(
            stream="counter:1",
            writer="w1",
            base=0,
            outcome="committed",
            version_after=1,
        )
        occ_trace.record(
            stream="counter:1",
            writer="w2",
            base=0,
            outcome="conflicted",
            version_after=1,
        )
    assert occ_trace.is_active() is False
    assert events == [
        {
            "stream": "counter:1",
            "writer": "w1",
            "base": 0,
            "outcome": "committed",
            "version_after": 1,
        },
        {
            "stream": "counter:1",
            "writer": "w2",
            "base": 0,
            "outcome": "conflicted",
            "version_after": 1,
        },
    ]


def test_record_defaults_writer_to_the_current_thread_id():
    # The adapters call ``record()`` without a writer. ``record()`` then uses the
    # thread id, which is unique to each concurrent unit of work.
    with occ_trace.capture() as events:
        occ_trace.record(stream="s", base=0, outcome="committed", version_after=1)
    assert events[0]["writer"] == str(threading.get_ident())


def test_capture_restores_even_on_error():
    with pytest.raises(RuntimeError):
        with occ_trace.capture():
            assert occ_trace.is_active() is True
            raise RuntimeError("boom")
    assert occ_trace.is_active() is False


def test_nested_captures_do_not_leak():
    with occ_trace.capture() as outer:
        occ_trace.record(
            stream="s", writer="outer", base=0, outcome="committed", version_after=1
        )
        with occ_trace.capture() as inner:
            occ_trace.record(
                stream="s", writer="inner", base=1, outcome="committed", version_after=2
            )
        assert [e["writer"] for e in inner] == ["inner"]
        assert occ_trace.is_active() is True
        occ_trace.record(
            stream="s", writer="outer2", base=0, outcome="conflicted", version_after=2
        )
    assert [e["writer"] for e in outer] == ["outer", "outer2"]
    assert occ_trace.is_active() is False


class _CaptureEndsOnAcquire:
    """Fake lock that ends the capture when ``record()`` acquires it.

    The fake reproduces this race: ``capture()`` exits while ``record()`` waits
    for the lock.
    """

    def __enter__(self) -> None:
        occ_trace._events = None

    def __exit__(self, *exc_info: object) -> None:
        return None


def test_record_drops_the_event_when_the_capture_ends_before_the_lock(monkeypatch):
    log: list = []
    monkeypatch.setattr(occ_trace, "_events", log)
    monkeypatch.setattr(occ_trace, "_lock", _CaptureEndsOnAcquire())

    occ_trace.record(
        stream="s", writer="w", base=0, outcome="committed", version_after=1
    )

    assert log == []
    assert occ_trace.is_active() is False


def test_record_is_thread_safe_under_contention():
    with occ_trace.capture() as events:

        def worker(n: int) -> None:
            occ_trace.record(
                stream="s",
                writer=str(n),
                base=0,
                outcome="conflicted",
                version_after=1,
            )

        # A hung daemon thread cannot keep the pytest process alive. The
        # ``is_alive`` assertion still fails when a worker hangs.
        threads = [
            threading.Thread(target=worker, args=(i,), daemon=True) for i in range(50)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not any(thread.is_alive() for thread in threads), "a worker hung"
    assert len(events) == 50
    assert {e["writer"] for e in events} == {str(i) for i in range(50)}
