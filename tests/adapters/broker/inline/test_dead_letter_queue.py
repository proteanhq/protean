"""Tests for the dead-letter queue of InlineBroker.

The broker keeps a dead-lettered message as an ordinary message on
``{stream}:dlq`` with a ``_dlq_metadata`` record, the same shape the engine
writes, so every ``DeadLetterQueuePort`` member reads and changes that stream.
"""

import threading
from collections import defaultdict
from datetime import UTC, datetime, timedelta, timezone

import pytest

from protean.adapters.broker import inline
from tests.shared import FrozenClock

STREAM = "test_stream"
DLQ_STREAM = f"{STREAM}:dlq"
GROUP = "test_consumer_group"
START = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def clock(test_domain):
    frozen = FrozenClock(START)
    test_domain.clock = frozen
    return frozen


def _dead_letter(broker, payload, group=GROUP, stream=STREAM):
    """Publish ``payload`` and nack it past a zero retry ceiling."""
    broker._adapter._max_retries = 0
    identifier = broker.publish(stream, payload)
    assert broker.get_next(stream, group) is not None
    assert broker.nack(stream, identifier, group) is True
    return identifier


def _engine_entry(original_id, failed_at, **metadata):
    """Build a DLQ message in the shape the engine's subscription writes.

    The engine's record has no ``failure_reason`` key.
    """
    return {
        "data": original_id,
        "_dlq_metadata": {
            "original_stream": STREAM,
            "original_id": original_id,
            "consumer_group": "app.Handler",
            "consumer": "app.Handler-1",
            "failed_at": failed_at,
            "retry_count": 3,
            **metadata,
        },
    }


class TestTheRetryCeilingDeadLetters:
    def test_the_entry_is_a_message_on_the_dlq_stream(self, broker, clock):
        identifier = _dead_letter(broker, {"foo": "bar"})

        [(dlq_id, message)] = broker._adapter._messages[DLQ_STREAM]
        assert message == {
            "foo": "bar",
            "_dlq_metadata": {
                "original_stream": STREAM,
                "original_id": identifier,
                "consumer_group": GROUP,
                "failure_reason": "max_retries_exceeded",
                "failed_at": START.isoformat(),
                "retry_count": 1,
            },
        }
        assert dlq_id != identifier

    def test_dlq_list_reads_the_entry(self, broker, clock):
        identifier = _dead_letter(broker, {"foo": "bar"})

        [entry] = broker.dlq_list([DLQ_STREAM])

        assert entry.original_id == identifier
        assert entry.stream == STREAM
        assert entry.consumer_group == GROUP
        assert entry.failure_reason == "max_retries_exceeded"
        assert entry.failed_at == START.isoformat()
        assert entry.retry_count == 1
        assert entry.dlq_stream == DLQ_STREAM

    def test_the_dead_lettered_message_is_not_redelivered(self, broker):
        _dead_letter(broker, {"foo": "bar"})

        assert broker.get_next(STREAM, GROUP) is None

    def test_every_exhausted_message_is_kept(self, broker):
        identifiers = [_dead_letter(broker, {"n": n}) for n in range(5)]

        entries = broker.dlq_list([DLQ_STREAM])

        assert sorted(e.original_id for e in entries) == sorted(identifiers)

    def test_each_entry_names_the_group_that_failed_it(self, broker):
        broker._adapter._max_retries = 0
        identifier = broker.publish(STREAM, {"foo": "bar"})
        assert broker.get_next(STREAM, "group1") is not None
        assert broker.get_next(STREAM, "group2") is not None

        broker.nack(STREAM, identifier, "group1")
        broker.ack(STREAM, identifier, "group2")

        [entry] = broker.dlq_list([DLQ_STREAM])
        assert entry.consumer_group == "group1"

    def test_a_disabled_dlq_discards_the_message(self, broker):
        broker._adapter._enable_dlq = False

        _dead_letter(broker, {"foo": "bar"})

        assert broker.dlq_depth(DLQ_STREAM) == 0
        assert DLQ_STREAM not in broker._adapter._messages

    def test_a_failed_dlq_write_keeps_the_message_in_flight(
        self, broker, clock, monkeypatch
    ):
        broker._adapter._max_retries = 0
        identifier = broker.publish(STREAM, {"foo": "bar"})
        assert broker.get_next(STREAM, GROUP) is not None
        _fail_dlq_writes(broker, monkeypatch)

        assert broker.nack(STREAM, identifier, GROUP) is False

        assert identifier in broker._adapter._in_flight[f"{STREAM}:{GROUP}"]
        monkeypatch.undo()
        broker._adapter._cleanup_stale_messages(GROUP, -1.0)
        [entry] = broker.dlq_list([DLQ_STREAM])
        assert entry.original_id == identifier


def _fail_dlq_writes(broker, monkeypatch):
    """Make every publication to a DLQ stream raise."""
    real_publish = broker._adapter.publish

    def publish(stream, message):
        if stream.endswith(":dlq"):
            raise RuntimeError("publish failed")
        return real_publish(stream, message)

    monkeypatch.setattr(broker._adapter, "publish", publish)


class TestTheTimeoutDeadLetters:
    def test_a_stale_message_is_dead_lettered_as_timeout(self, broker, clock):
        broker._adapter._message_timeout = 0.0
        identifier = broker.publish(STREAM, {"foo": "bar"})
        assert broker.get_next(STREAM, GROUP) is not None

        broker._adapter._cleanup_stale_messages(GROUP, -1.0)

        [entry] = broker.dlq_list([DLQ_STREAM])
        assert entry.original_id == identifier
        assert entry.failure_reason == "timeout"
        assert entry.failed_at == START.isoformat()

    def test_a_failed_dlq_write_keeps_the_stale_message_in_flight(
        self, broker, clock, monkeypatch
    ):
        identifier = broker.publish(STREAM, {"foo": "bar"})
        assert broker.get_next(STREAM, GROUP) is not None
        _fail_dlq_writes(broker, monkeypatch)

        with pytest.raises(RuntimeError, match="publish failed"):
            broker._adapter._cleanup_stale_messages(GROUP, -1.0)

        assert identifier in broker._adapter._in_flight[f"{STREAM}:{GROUP}"]
        monkeypatch.undo()
        broker._adapter._cleanup_stale_messages(GROUP, -1.0)
        [entry] = broker.dlq_list([DLQ_STREAM])
        assert entry.failure_reason == "timeout"


class TestDepth:
    def test_depth_counts_the_entries(self, broker):
        for n in range(3):
            _dead_letter(broker, {"n": n})

        assert broker.dlq_depth(DLQ_STREAM) == 3

    def test_depth_counts_engine_written_entries(self, broker):
        broker.publish(DLQ_STREAM, _engine_entry("a", START.isoformat()))
        broker.publish(DLQ_STREAM, _engine_entry("b", START.isoformat()))

        assert broker.dlq_depth(DLQ_STREAM) == 2

    def test_depth_of_an_unknown_stream_is_zero(self, broker):
        assert broker.dlq_depth("missing:dlq") == 0


class TestEngineWrittenEntries:
    def test_an_entry_without_a_failure_reason_parses_as_unknown(self, broker):
        broker.publish(DLQ_STREAM, _engine_entry("orig-1", START.isoformat()))

        [entry] = broker.dlq_list([DLQ_STREAM])

        assert entry.original_id == "orig-1"
        assert entry.consumer_group == "app.Handler"
        assert entry.failure_reason == "unknown"
        assert entry.retry_count == 3


class TestEntriesWithAMalformedRecord:
    @pytest.mark.parametrize(
        "metadata", [None, "broken", ["a"]], ids=["none", "string", "list"]
    )
    def test_a_record_that_is_not_a_dict_takes_the_defaults(self, broker, metadata):
        dlq_id = broker.publish(DLQ_STREAM, {"k": "v", "_dlq_metadata": metadata})

        [entry] = broker.dlq_list([DLQ_STREAM])

        assert entry.dlq_id == dlq_id
        assert entry.original_id == dlq_id
        assert entry.stream == STREAM
        assert entry.consumer_group == ""
        assert entry.failure_reason == "unknown"
        assert entry.failed_at is None
        assert entry.retry_count == 0
        assert broker.dlq_trim(DLQ_STREAM, START) == 0
        assert broker.dlq_depth(DLQ_STREAM) == 1

    def test_a_retry_count_that_is_not_a_number_reads_as_zero(self, broker):
        broker.publish(
            DLQ_STREAM, _engine_entry("orig-1", START.isoformat(), retry_count="abc")
        )

        [entry] = broker.dlq_list([DLQ_STREAM])

        assert entry.retry_count == 0

    def test_a_failed_at_that_is_not_a_string_sorts_last(self, broker):
        broker.publish(DLQ_STREAM, _engine_entry("orig-int", 12345))
        broker.publish(DLQ_STREAM, _engine_entry("orig-str", START.isoformat()))

        entries = broker.dlq_list([DLQ_STREAM])

        assert [e.original_id for e in entries] == ["orig-str", "orig-int"]
        assert entries[1].failed_at is None

    def test_failure_times_in_different_offsets_sort_by_the_instant(self, broker):
        earlier = START.astimezone(timezone(timedelta(hours=5)))
        later = (START + timedelta(hours=1)).astimezone(timezone(timedelta(hours=-5)))
        broker.publish(DLQ_STREAM, _engine_entry("orig-later", later.isoformat()))
        broker.publish(DLQ_STREAM, _engine_entry("orig-earlier", earlier.isoformat()))

        entries = broker.dlq_list([DLQ_STREAM])

        assert [e.original_id for e in entries] == ["orig-later", "orig-earlier"]


class TestTrim:
    def _two_entries(self, broker, clock):
        """Dead-letter one message at ``START`` and one an hour later."""
        _dead_letter(broker, {"n": "old"})
        clock.advance(timedelta(hours=1))
        _dead_letter(broker, {"n": "new"})

    def test_a_cutoff_before_every_entry_removes_nothing(self, broker, clock):
        self._two_entries(broker, clock)

        removed = broker.dlq_trim(DLQ_STREAM, START - timedelta(seconds=1))

        assert removed == 0
        assert broker.dlq_depth(DLQ_STREAM) == 2

    def test_a_cutoff_between_entries_removes_the_older(self, broker, clock):
        self._two_entries(broker, clock)

        removed = broker.dlq_trim(DLQ_STREAM, START + timedelta(minutes=30))

        assert removed == 1
        [entry] = broker.dlq_list([DLQ_STREAM])
        assert entry.payload["n"] == "new"

    def test_a_cutoff_after_every_entry_removes_all(self, broker, clock):
        self._two_entries(broker, clock)

        removed = broker.dlq_trim(DLQ_STREAM, START + timedelta(hours=2))

        assert removed == 2
        assert broker.dlq_depth(DLQ_STREAM) == 0

    def test_an_entry_failed_at_the_cutoff_is_kept(self, broker, clock):
        _dead_letter(broker, {"n": 1})

        assert broker.dlq_trim(DLQ_STREAM, START) == 0
        assert broker.dlq_depth(DLQ_STREAM) == 1

    def test_a_cutoff_in_another_time_zone_compares_the_instant(self, broker, clock):
        _dead_letter(broker, {"n": 1})
        later = (START + timedelta(minutes=1)).astimezone(timezone(timedelta(hours=-5)))

        assert broker.dlq_trim(DLQ_STREAM, later) == 1

    @pytest.mark.parametrize(
        "failed_at",
        [None, 12345, "not a time", "2026-01-01T00:00:00"],
        ids=["missing", "not-a-string", "unparseable", "naive"],
    )
    def test_an_entry_without_a_usable_failed_at_is_kept(self, broker, failed_at):
        message = _engine_entry("orig-1", failed_at)
        if failed_at is None:
            del message["_dlq_metadata"]["failed_at"]
        broker.publish(DLQ_STREAM, message)
        broker.publish(DLQ_STREAM, _engine_entry("orig-2", "2026-01-01T00:00:00+00:00"))

        removed = broker.dlq_trim(DLQ_STREAM, START)

        assert removed == 1
        [entry] = broker.dlq_list([DLQ_STREAM])
        assert entry.original_id == "orig-1"

    def test_a_naive_cutoff_is_rejected(self, broker):
        with pytest.raises(ValueError, match="timezone-aware"):
            broker.dlq_trim(DLQ_STREAM, datetime(2026, 1, 1))

    def test_a_stream_id_cutoff_is_rejected(self, broker):
        with pytest.raises(TypeError, match="older_than must be a timezone-aware"):
            broker._adapter.dlq_trim(DLQ_STREAM, "1767225600000-0")

    def test_trimming_an_unknown_stream_removes_nothing(self, broker):
        assert broker.dlq_trim("missing:dlq", START) == 0


class TestReplay:
    def test_replay_republishes_without_the_metadata(self, broker):
        _dead_letter(broker, {"foo": "bar"})
        [entry] = broker.dlq_list([DLQ_STREAM])

        assert broker.dlq_replay(DLQ_STREAM, entry.dlq_id, STREAM) is True

        assert broker.dlq_depth(DLQ_STREAM) == 0
        retrieved = broker.get_next(STREAM, GROUP)
        assert retrieved is not None
        assert retrieved[1] == {"foo": "bar"}

    def test_replaying_an_unknown_id_returns_false(self, broker):
        _dead_letter(broker, {"foo": "bar"})

        assert broker.dlq_replay(DLQ_STREAM, "missing", STREAM) is False
        assert broker.dlq_depth(DLQ_STREAM) == 1

    def test_replay_all_republishes_every_entry(self, broker):
        for n in range(3):
            _dead_letter(broker, {"n": n})

        assert broker.dlq_replay_all(DLQ_STREAM, "target") == 3

        assert broker.dlq_depth(DLQ_STREAM) == 0
        replayed = [broker.get_next("target", GROUP) for _ in range(3)]
        assert [message for _, message in replayed] == [{"n": 0}, {"n": 1}, {"n": 2}]

    def test_a_replayed_message_is_not_dead_lettered_again_by_the_replay(self, broker):
        _dead_letter(broker, {"foo": "bar"})

        broker.dlq_replay_all(DLQ_STREAM, STREAM)

        assert broker.dlq_depth(DLQ_STREAM) == 0


class TestPurge:
    def test_purge_removes_every_entry(self, broker):
        for n in range(4):
            _dead_letter(broker, {"n": n})

        assert broker.dlq_purge(DLQ_STREAM) == 4
        assert broker.dlq_depth(DLQ_STREAM) == 0

    def test_purging_an_unknown_stream_removes_nothing(self, broker):
        assert broker.dlq_purge("missing:dlq") == 0


class TestAGroupReadingTheDLQStream:
    """A consumer group can read ``{stream}:dlq`` like any stream. Removing
    entries before its position must not make it skip an unread entry."""

    READER = "dlq-reader"

    def _three_entries_one_read(self, broker, clock):
        for n in range(3):
            _dead_letter(broker, {"n": n})
            clock.advance(timedelta(hours=1))
        first = broker.get_next(DLQ_STREAM, self.READER)
        assert first is not None
        broker.ack(DLQ_STREAM, first[0], self.READER)

    def _next_n(self, broker):
        retrieved = broker.get_next(DLQ_STREAM, self.READER)
        return None if retrieved is None else retrieved[1]["n"]

    def test_trim_keeps_the_next_unread_entry(self, broker, clock):
        self._three_entries_one_read(broker, clock)

        assert broker.dlq_trim(DLQ_STREAM, START + timedelta(minutes=30)) == 1

        assert self._next_n(broker) == 1

    def test_replay_keeps_the_next_unread_entry(self, broker, clock):
        self._three_entries_one_read(broker, clock)
        [first] = [e for e in broker.dlq_list([DLQ_STREAM]) if e.payload["n"] == 0]

        assert broker.dlq_replay(DLQ_STREAM, first.dlq_id, "target") is True

        assert self._next_n(broker) == 1

    def test_removing_an_unread_entry_leaves_the_position(self, broker, clock):
        self._three_entries_one_read(broker, clock)
        [second] = [e for e in broker.dlq_list([DLQ_STREAM]) if e.payload["n"] == 1]

        assert broker.dlq_replay(DLQ_STREAM, second.dlq_id, "target") is True

        assert self._next_n(broker) == 2

    def test_purge_moves_the_position_to_the_start(self, broker, clock):
        self._three_entries_one_read(broker, clock)
        broker.dlq_purge(DLQ_STREAM)

        _dead_letter(broker, {"n": 3})

        assert self._next_n(broker) == 3

    def test_a_group_on_the_dlq_of_the_dlq_keeps_its_position(self, broker, clock):
        self._three_entries_one_read(broker, clock)
        nested = f"{DLQ_STREAM}:dlq"
        broker.publish(nested, {"n": "nested"})
        assert broker.get_next(nested, self.READER) is not None
        position_key = f"{nested}:{self.READER}"
        before = broker._adapter._consumer_positions[position_key]

        broker.dlq_purge(DLQ_STREAM)

        assert broker._adapter._consumer_positions[position_key] == before

    def test_a_replayed_entry_in_flight_cannot_be_nacked_back(self, broker, clock):
        for n in range(2):
            _dead_letter(broker, {"n": n})
        first = broker.get_next(DLQ_STREAM, self.READER)
        assert broker.get_next(DLQ_STREAM, self.READER) is not None

        assert broker.dlq_replay(DLQ_STREAM, first[0], "target") is True

        assert broker.nack(DLQ_STREAM, first[0], self.READER) is False
        assert broker.get_next(DLQ_STREAM, self.READER) is None
        assert [e.payload["n"] for e in broker.dlq_list([DLQ_STREAM])] == [1]

    def test_a_purged_entry_waiting_for_retry_is_not_redelivered(self, broker, clock):
        _dead_letter(broker, {"n": 0})
        broker._adapter._max_retries = 3
        broker._adapter._retry_delay = 0
        retrieved = broker.get_next(DLQ_STREAM, self.READER)
        assert broker.nack(DLQ_STREAM, retrieved[0], self.READER) is True

        assert broker.dlq_purge(DLQ_STREAM) == 1

        assert broker.get_next(DLQ_STREAM, self.READER) is None
        assert broker.dlq_depth(DLQ_STREAM) == 0

    def test_a_redelivered_entry_is_listed_and_replayed_once(self, broker, clock):
        _dead_letter(broker, {"n": 0})
        broker._adapter._max_retries = 3
        broker._adapter._retry_delay = 0
        retrieved = broker.get_next(DLQ_STREAM, self.READER)
        assert broker.nack(DLQ_STREAM, retrieved[0], self.READER) is True

        redelivered = broker.get_next(DLQ_STREAM, self.READER)

        assert redelivered[0] == retrieved[0]
        assert broker.dlq_depth(DLQ_STREAM) == 1
        assert len(broker.dlq_list([DLQ_STREAM])) == 1
        assert broker.dlq_replay(DLQ_STREAM, retrieved[0], "target") is True
        assert broker.dlq_depth(DLQ_STREAM) == 0
        assert len(broker._adapter._messages["target"]) == 1

    def test_a_purged_entry_queued_for_redelivery_is_not_redelivered(
        self, broker, clock
    ):
        for n in range(2):
            _dead_letter(broker, {"n": n})
        broker._adapter._max_retries = 3
        broker._adapter._retry_delay = 0
        retrieved = [broker.get_next(DLQ_STREAM, self.READER) for _ in range(2)]
        for identifier, _message in retrieved:
            assert broker.nack(DLQ_STREAM, identifier, self.READER) is True
        assert broker.get_next(DLQ_STREAM, self.READER) is not None
        group_key = f"{DLQ_STREAM}:{self.READER}"
        assert len(broker._adapter._redeliveries[group_key]) == 1

        assert broker.dlq_purge(DLQ_STREAM) == 2

        assert broker.get_next(DLQ_STREAM, self.READER) is None

    def test_a_group_name_with_a_colon_keeps_its_position(self, broker, clock):
        reader = "app:reader"
        for n in range(3):
            _dead_letter(broker, {"n": n})
        first = broker.get_next(DLQ_STREAM, reader)
        broker.ack(DLQ_STREAM, first[0], reader)

        broker.dlq_purge(DLQ_STREAM)
        _dead_letter(broker, {"n": 3})

        retrieved = broker.get_next(DLQ_STREAM, reader)
        assert retrieved is not None
        assert retrieved[1]["n"] == 3


class _Worker:
    """Run ``target`` in a thread and keep its return value or exception."""

    def __init__(self, target):
        self.result = None
        self.error = None
        # A daemon thread lets the test process exit when a deadlock leaves it stuck.
        self._thread = threading.Thread(target=self._run, args=(target,), daemon=True)

    def _run(self, target):
        try:
            self.result = target()
        except BaseException as exc:
            self.error = exc

    def start(self):
        self._thread.start()

    def join(self, timeout):
        self._thread.join(timeout)

    def finish(self):
        """Wait for the thread, fail on a hang, and re-raise its exception."""
        self._thread.join(5)
        assert not self._thread.is_alive(), "the thread did not finish"
        if self.error is not None:
            raise self.error
        return self.result


class TestTrimInAWorkerThread:
    """A trim in one thread and a replay or publish in another do not interleave."""

    CUTOFF = START + timedelta(minutes=30)

    def test_a_replay_during_a_trim_keeps_the_fresh_entry(self, broker, monkeypatch):
        expired_id = broker.publish(
            DLQ_STREAM, _engine_entry("expired", START.isoformat())
        )
        fresh_id = broker.publish(
            DLQ_STREAM,
            _engine_entry("fresh", (START + timedelta(hours=1)).isoformat()),
        )
        paused = threading.Event()
        resume = threading.Event()
        original = inline._failed_before
        calls = []

        def pause_after_the_second_entry(message, older_than):
            result = original(message, older_than)
            calls.append(message)
            if len(calls) == 2:
                paused.set()
                assert resume.wait(5)
            return result

        monkeypatch.setattr(inline, "_failed_before", pause_after_the_second_entry)

        trim = _Worker(lambda: broker.dlq_trim(DLQ_STREAM, self.CUTOFF))
        trim.start()
        assert paused.wait(5)
        replay = _Worker(lambda: broker.dlq_replay(DLQ_STREAM, expired_id, STREAM))
        replay.start()
        replay.join(0.2)
        resume.set()

        assert trim.finish() == 1
        assert replay.finish() is False
        assert [entry.dlq_id for entry in broker.dlq_list([DLQ_STREAM])] == [fresh_id]
        assert broker._adapter._messages.get(STREAM, []) == []

    def test_a_publish_during_a_trim_is_kept(self, broker):
        broker.publish(DLQ_STREAM, _engine_entry("expired", START.isoformat()))
        paused = threading.Event()
        resume = threading.Event()

        class PauseOnTheFirstStore(defaultdict):
            held = False

            def __setitem__(self, key, value):
                if key == DLQ_STREAM and not self.held:
                    type(self).held = True
                    paused.set()
                    assert resume.wait(5)
                super().__setitem__(key, value)

        messages = PauseOnTheFirstStore(list)
        messages.update(broker._adapter._messages)
        broker._adapter._messages = messages

        trim = _Worker(lambda: broker.dlq_trim(DLQ_STREAM, self.CUTOFF))
        trim.start()
        assert paused.wait(5)
        publish = _Worker(
            lambda: broker.publish(
                DLQ_STREAM,
                _engine_entry("new", (START + timedelta(hours=1)).isoformat()),
            )
        )
        publish.start()
        publish.join(0.2)
        resume.set()

        assert trim.finish() == 1
        new_id = publish.finish()
        assert [entry.dlq_id for entry in broker.dlq_list([DLQ_STREAM])] == [new_id]


LOCKED_CALLS = {
    "publish": lambda adapter: adapter.publish(STREAM, {"n": 1}),
    "read": lambda adapter: adapter.read(STREAM, GROUP, 1),
    "ack": lambda adapter: adapter.ack(STREAM, "missing", GROUP),
    "nack": lambda adapter: adapter.nack(STREAM, "missing", GROUP),
    "dlq_list": lambda adapter: adapter.dlq_list([DLQ_STREAM]),
    "dlq_get": lambda adapter: adapter.dlq_get(DLQ_STREAM, "missing"),
    "dlq_replay": lambda adapter: adapter.dlq_replay(DLQ_STREAM, "missing", STREAM),
    "dlq_replay_all": lambda adapter: adapter.dlq_replay_all(DLQ_STREAM, STREAM),
    "dlq_purge": lambda adapter: adapter.dlq_purge(DLQ_STREAM),
    "dlq_trim": lambda adapter: adapter.dlq_trim(DLQ_STREAM, START),
    "dlq_depth": lambda adapter: adapter.dlq_depth(DLQ_STREAM),
    "create_group": lambda adapter: adapter.create_group(STREAM, GROUP),
    "mark_subscription_owned": lambda adapter: adapter.mark_subscription_owned(
        STREAM, GROUP
    ),
    "consumer_groups": lambda adapter: adapter.consumer_groups(),
    "clear": lambda adapter: adapter.clear(),
    "health": lambda adapter: adapter.health(),
}


class TestEveryPublicMethodHoldsTheLock:
    @pytest.mark.parametrize("name", sorted(LOCKED_CALLS))
    def test_the_method_waits_for_another_thread_that_holds_the_lock(
        self, broker, name
    ):
        adapter = broker._adapter
        call = LOCKED_CALLS[name]

        with adapter._lock:
            worker = _Worker(lambda: call(adapter))
            worker.start()
            worker.join(0.2)
            assert worker._thread.is_alive(), f"{name} ran without the lock"

        worker.finish()


class TestANestedCallDoesNotDeadlock:
    """A locked method that calls another locked method finishes in a worker thread.

    Each scenario runs whole in the worker, because ``read`` always calls
    ``create_group`` and would deadlock the main thread under a plain lock.
    """

    @pytest.fixture(autouse=True)
    def release_a_deadlocked_lock(self, broker):
        # A deadlocked worker never releases the lock, and the broker's
        # teardown would then wait on it forever.
        yield
        broker._adapter._lock = threading.RLock()

    def test_read_on_a_new_group(self, broker):
        def scenario():
            broker.publish(STREAM, {"n": 1})
            return broker._adapter.read(STREAM, "new_group", 1)

        worker = _Worker(scenario)
        worker.start()

        [message] = worker.finish()
        assert message[1] == {"n": 1}

    def test_nack_past_the_retry_limit(self, broker, clock):
        def scenario():
            _dead_letter(broker, {"n": 1})
            return broker.dlq_depth(DLQ_STREAM)

        worker = _Worker(scenario)
        worker.start()

        assert worker.finish() == 1

    def test_dlq_replay(self, broker, clock):
        def scenario():
            _dead_letter(broker, {"n": 1})
            [entry] = broker.dlq_list([DLQ_STREAM])
            return broker.dlq_replay(DLQ_STREAM, entry.dlq_id, STREAM)

        worker = _Worker(scenario)
        worker.start()

        assert worker.finish() is True
        assert broker.dlq_depth(DLQ_STREAM) == 0
        assert [message for _id, message in broker._adapter._messages[STREAM]][-1] == {
            "n": 1
        }

    def test_dlq_replay_all(self, broker, clock):
        def scenario():
            for n in range(2):
                _dead_letter(broker, {"n": n})
            return broker.dlq_replay_all(DLQ_STREAM, STREAM)

        worker = _Worker(scenario)
        worker.start()

        assert worker.finish() == 2
        assert broker.dlq_depth(DLQ_STREAM) == 0
