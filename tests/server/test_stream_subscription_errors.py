"""Retry, DLQ, trace and priority lane handling in StreamSubscription.

The retry and DLQ logic uses only the broker's ack, nack and publish, so these
tests run on the domain's inline broker. Each test reads the outcome back from
the broker: an ACKed message is gone, a NACKed message comes back on the next
read, and a dead-lettered message is on the DLQ stream.
"""

import logging
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler, handle
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.eventing import Message
from tests.server.test_trace_correlation import _attach_recording_redis


class StreamTestAggregate(Aggregate):
    test_id: Identifier(required=True)
    message: String()


class StreamTestEvent(Event, part_of=StreamTestAggregate):
    test_id: Identifier(required=True)
    message: String()


class SucceedingHandler(EventHandler, part_of=StreamTestAggregate):
    @handle(StreamTestEvent)
    def handle_event(self, event):
        pass


class AlwaysFailingHandler(EventHandler, part_of=StreamTestAggregate):
    @handle(StreamTestEvent)
    def handle_event(self, event):
        raise RuntimeError("Always fails")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(StreamTestAggregate)
    test_domain.register(StreamTestEvent)
    test_domain.register(SucceedingHandler)
    test_domain.register(AlwaysFailingHandler)
    test_domain.init(traverse=False)


@pytest.fixture
def broker(test_domain, monkeypatch):
    """Return the domain's inline broker, set to redeliver a NACKed message at once."""
    broker = test_domain.brokers["default"]
    monkeypatch.setattr(broker._adapter, "_retry_delay", 0)
    return broker


def _make_subscription(
    test_domain,
    handler_cls,
    max_retries: int = 3,
    retry_delay_seconds: float = 0,
    enable_dlq: bool = True,
    lanes_enabled: bool = False,
) -> StreamSubscription:
    engine = Engine(test_domain, test_mode=True)

    if lanes_enabled:
        test_domain.config["server"]["priority_lanes"] = {
            "enabled": True,
            "backfill_suffix": "backfill",
        }

    sub = StreamSubscription(
        engine=engine,
        stream_category="test_stream",
        handler=handler_cls,
        max_retries=max_retries,
        retry_delay_seconds=retry_delay_seconds,
        enable_dlq=enable_dlq,
    )
    sub.broker = test_domain.brokers["default"]
    return sub


def _read_ids(sub, stream: str | None = None) -> list[str]:
    messages = sub.broker.read(stream or sub.stream_category, sub.consumer_group, 10)
    return [identifier for identifier, _ in messages]


def _deliver(sub, payload: dict, stream: str | None = None) -> str:
    stream = stream or sub.stream_category
    sub.broker.publish(stream, payload)
    [identifier] = _read_ids(sub, stream)
    return identifier


def _dlq(sub, dlq_stream: str) -> list[dict]:
    return [payload for _, payload in sub.broker.read(dlq_stream, "inspector", 10)]


def _streams(sub) -> set[str]:
    """Name every stream on the broker that has received a message."""
    return set(sub.broker.health()["details"]["streams"]["names"])


def _in_flight(sub, stream: str) -> int:
    """Count the group's delivered, unacknowledged messages on ``stream``."""
    return len(sub.broker._adapter._in_flight[f"{stream}:{sub.consumer_group}"])


def _publish_fails(broker, monkeypatch, times: int | None = None) -> None:
    """Make DLQ publishes raise, for the first ``times`` calls or for all."""
    real_publish = broker.publish
    calls = {"count": 0}

    def publish(stream, message):
        calls["count"] += 1
        if times is None or calls["count"] <= times:
            raise Exception("Broker down")
        return real_publish(stream, message)

    monkeypatch.setattr(broker, "publish", publish)


class TestBlockingTimeoutAtConstruction:
    @pytest.mark.parametrize("timeout_ms", [0, -1])
    def test_argument_must_be_positive(self, test_domain, timeout_ms):
        with pytest.raises(ConfigurationError, match="must be positive"):
            StreamSubscription(
                engine=Engine(test_domain, test_mode=True),
                stream_category="test_stream",
                handler=SucceedingHandler,
                blocking_timeout_ms=timeout_ms,
            )

    def test_server_config_value_must_be_positive(self, test_domain):
        test_domain.config["server"]["stream_subscription"]["blocking_timeout_ms"] = 0
        with pytest.raises(ConfigurationError, match="must be positive"):
            StreamSubscription(
                engine=Engine(test_domain, test_mode=True),
                stream_category="test_stream",
                handler=SucceedingHandler,
            )

    def test_positive_value_is_kept(self, test_domain):
        sub = StreamSubscription(
            engine=Engine(test_domain, test_mode=True),
            stream_category="test_stream",
            handler=SucceedingHandler,
            blocking_timeout_ms=1,
        )
        assert sub.blocking_timeout_ms == 1


class TestRetryToDLQRoundTrip:
    @pytest.mark.asyncio
    async def test_full_3_retry_to_dlq(self, test_domain, broker):
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=3)
        payload = {"data": "important"}
        identifier = _deliver(sub, payload)

        # Failures 1 and 2 NACK the message, so it comes back on the next read.
        for attempt in (1, 2):
            await sub.handle_failed_message(identifier, payload)
            assert sub.retry_counts[f"test_stream:{identifier}"] == attempt
            assert _dlq(sub, "test_stream:dlq") == []
            assert _read_ids(sub) == [identifier]

        # Failure 3 moves the message to the DLQ and ACKs it.
        await sub.handle_failed_message(identifier, payload)
        assert sub.retry_counts == {}
        [dlq_msg] = _dlq(sub, "test_stream:dlq")
        assert dlq_msg["data"] == "important"
        assert dlq_msg["_dlq_metadata"]["retry_count"] == 3
        assert dlq_msg["_dlq_metadata"]["original_stream"] == "test_stream"
        assert dlq_msg["_dlq_metadata"]["original_id"] == identifier
        assert dlq_msg["_dlq_metadata"]["consumer_group"] == sub.consumer_group
        assert dlq_msg["_dlq_metadata"]["consumer"] == sub.consumer_name
        assert _read_ids(sub) == []
        assert _in_flight(sub, "test_stream") == 0
        assert _streams(sub) == {"test_stream", "test_stream:dlq"}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("lanes_enabled", [False, True])
    async def test_max_retries_1_single_retry(self, test_domain, broker, lanes_enabled):
        sub = _make_subscription(
            test_domain,
            AlwaysFailingHandler,
            max_retries=1,
            lanes_enabled=lanes_enabled,
        )
        identifier = _deliver(sub, {"data": "x"})

        await sub.handle_failed_message(identifier, {"data": "x"}, stream="test_stream")

        assert sub.retry_counts == {}
        assert len(_dlq(sub, "test_stream:dlq")) == 1

    @pytest.mark.asyncio
    async def test_retry_count_cleared_on_ack(self, test_domain, broker):
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=5)
        identifier = _deliver(sub, {"data": "x"})

        await sub.handle_failed_message(identifier, {"data": "x"})
        assert sub.retry_counts[f"test_stream:{identifier}"] == 1

        # A direct ACK stands in for a successful second attempt.
        assert _read_ids(sub) == [identifier]
        assert await sub._acknowledge_message(identifier) is True

        assert sub.retry_counts == {}
        assert _read_ids(sub) == []


class RecordingBroker:
    """Records ack, nack and publish calls, and scripts reclaimed counts.

    The inline broker assigns its own ids, so it cannot put the same id on the
    primary and the backfill stream. On Redis the two streams assign ids
    independently and can hand out the same one.
    """

    def __init__(self, reclaimed: dict[str, dict[str, int]] | None = None):
        self.reclaimed = reclaimed or {}
        self.acks: list[tuple[str, str]] = []
        self.nacks: list[tuple[str, str]] = []
        self.published: list[tuple[str, dict]] = []

    def ack(self, stream, identifier, consumer_group):
        self.acks.append((stream, identifier))
        return True

    def nack(self, stream, identifier, consumer_group):
        self.nacks.append((stream, identifier))
        return True

    def publish(self, stream, message):
        self.published.append((stream, message))
        return "dlq-1"

    def _reclaim_idle_pending(self, stream, consumer_group, consumer_name, idle_ms):
        return dict(self.reclaimed.get(stream, {}))


SHARED_ID = "1-0"


def _lanes_sub_on_recording_broker(test_domain, max_retries=3, reclaimed=None):
    sub = _make_subscription(
        test_domain, AlwaysFailingHandler, max_retries=max_retries, lanes_enabled=True
    )
    sub.broker = RecordingBroker(reclaimed)
    return sub


class TestRetryCountsPerStream:
    """An id pending on both the primary and the backfill stream keeps one retry count per stream."""

    @pytest.mark.asyncio
    async def test_primary_ack_keeps_the_backfill_count(self, test_domain):
        sub = _lanes_sub_on_recording_broker(test_domain)
        primary_key = f"{sub.stream_category}:{SHARED_ID}"
        backfill_key = f"{sub.backfill_stream}:{SHARED_ID}"

        await sub.handle_failed_message(
            SHARED_ID, {"data": "x"}, stream=sub.backfill_stream
        )
        assert sub.retry_counts == {backfill_key: 1}

        assert await sub._acknowledge_message(SHARED_ID, stream=sub.stream_category)

        assert sub.broker.acks == [(sub.stream_category, SHARED_ID)]
        assert sub.retry_counts == {backfill_key: 1}
        assert primary_key not in sub.retry_counts

    @pytest.mark.asyncio
    async def test_backfill_ack_keeps_the_primary_count(self, test_domain):
        sub = _lanes_sub_on_recording_broker(test_domain)
        primary_key = f"{sub.stream_category}:{SHARED_ID}"
        backfill_key = f"{sub.backfill_stream}:{SHARED_ID}"

        await sub.handle_failed_message(SHARED_ID, {"data": "x"})
        assert sub.retry_counts == {primary_key: 1}

        assert await sub._acknowledge_message(SHARED_ID, stream=sub.backfill_stream)

        assert sub.broker.acks == [(sub.backfill_stream, SHARED_ID)]
        assert sub.retry_counts == {primary_key: 1}
        assert backfill_key not in sub.retry_counts

    @pytest.mark.asyncio
    async def test_backfill_entry_reaches_its_dlq_after_max_retries(self, test_domain):
        sub = _lanes_sub_on_recording_broker(test_domain, max_retries=3)
        redis = _attach_recording_redis(sub.engine.emitter)
        primary_key = f"{sub.stream_category}:{SHARED_ID}"
        backfill_key = f"{sub.backfill_stream}:{SHARED_ID}"
        # The primary entry with the same id has failed once already.
        await sub.handle_failed_message(SHARED_ID, {"data": "primary"})
        assert sub.retry_counts == {primary_key: 1}

        for attempt in (1, 2):
            await sub.handle_failed_message(
                SHARED_ID, {"data": "backfill"}, stream=sub.backfill_stream
            )
            assert sub.retry_counts == {primary_key: 1, backfill_key: attempt}
            assert sub.broker.published == []

        # The test sets a different primary count to check that the DLQ message
        # carries the backfill count.
        sub.retry_counts[primary_key] = 2
        await sub.handle_failed_message(
            SHARED_ID, {"data": "backfill"}, stream=sub.backfill_stream
        )

        [(dlq_stream, dlq_msg)] = sub.broker.published
        assert dlq_stream == sub.backfill_dlq_stream
        assert dlq_msg["data"] == "backfill"
        assert dlq_msg["_dlq_metadata"]["original_stream"] == sub.backfill_stream
        assert dlq_msg["_dlq_metadata"]["original_id"] == SHARED_ID
        assert dlq_msg["_dlq_metadata"]["retry_count"] == 3
        [dlq_trace] = [t for t in redis.traces() if t["event"] == "message.dlq"]
        assert dlq_trace["stream"] == sub.backfill_stream
        assert dlq_trace["metadata"]["retry_count"] == 3
        assert sub.broker.acks == [(sub.backfill_stream, SHARED_ID)]
        assert sub.retry_counts == {primary_key: 2}

    @pytest.mark.asyncio
    async def test_dlq_retry_count_reads_this_streams_count(self, test_domain):
        """The DLQ message and trace carry the stream's own retry count.

        ``max_retries`` is above that count, so a fallback to ``max_retries``
        would show in the result.
        """
        sub = _lanes_sub_on_recording_broker(test_domain, max_retries=5)
        redis = _attach_recording_redis(sub.engine.emitter)
        sub.retry_counts[f"{sub.stream_category}:{SHARED_ID}"] = 4
        sub.retry_counts[f"{sub.backfill_stream}:{SHARED_ID}"] = 2

        assert await sub.move_to_dlq(SHARED_ID, {}, stream=sub.backfill_stream)

        [(_, dlq_msg)] = sub.broker.published
        assert dlq_msg["_dlq_metadata"]["retry_count"] == 2
        [dlq_trace] = redis.traces()
        assert dlq_trace["metadata"]["retry_count"] == 2

    @pytest.mark.asyncio
    async def test_reclaimed_counts_are_keyed_by_stream(self, test_domain):
        sub = _lanes_sub_on_recording_broker(
            test_domain,
            reclaimed={
                "test_stream": {SHARED_ID: 2},
                "test_stream:backfill": {SHARED_ID: 1},
            },
        )

        await sub._reclaim_idle_pending(sub.stream_category)
        await sub._reclaim_idle_pending(sub.backfill_stream)

        assert sub.retry_counts == {
            f"{sub.stream_category}:{SHARED_ID}": 2,
            f"{sub.backfill_stream}:{SHARED_ID}": 1,
        }

    @pytest.mark.asyncio
    async def test_reclaimed_count_carries_toward_max_retries(self, test_domain):
        sub = _lanes_sub_on_recording_broker(
            test_domain, max_retries=3, reclaimed={"test_stream": {SHARED_ID: 2}}
        )
        await sub._reclaim_idle_pending(sub.stream_category)

        await sub.handle_failed_message(SHARED_ID, {"data": "x"})

        [(dlq_stream, dlq_msg)] = sub.broker.published
        assert dlq_stream == sub.dlq_stream
        assert dlq_msg["_dlq_metadata"]["retry_count"] == 3
        assert sub.broker.nacks == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("lanes_enabled", [False, True])
    async def test_single_stream_entry_dead_letters_on_the_last_failure(
        self, test_domain, lanes_enabled
    ):
        sub = _make_subscription(
            test_domain,
            AlwaysFailingHandler,
            max_retries=3,
            lanes_enabled=lanes_enabled,
        )
        sub.broker = RecordingBroker()

        for _ in range(2):
            await sub.handle_failed_message(SHARED_ID, {"data": "x"})
        assert sub.broker.published == []
        assert sub.broker.nacks == [(sub.stream_category, SHARED_ID)] * 2

        await sub.handle_failed_message(SHARED_ID, {"data": "x"})

        [(dlq_stream, _)] = sub.broker.published
        assert dlq_stream == sub.dlq_stream
        assert sub.retry_counts == {}


class TestPriorityLanesDLQ:
    @pytest.mark.asyncio
    async def test_backfill_stream_routes_to_backfill_dlq(self, test_domain, broker):
        sub = _make_subscription(
            test_domain, AlwaysFailingHandler, max_retries=1, lanes_enabled=True
        )
        identifier = _deliver(sub, {"data": "x"}, stream=sub.backfill_stream)

        await sub.handle_failed_message(
            identifier, {"data": "x"}, stream=sub.backfill_stream
        )

        assert _dlq(sub, "test_stream:dlq") == []
        [dlq_msg] = _dlq(sub, "test_stream:backfill:dlq")
        assert dlq_msg["_dlq_metadata"]["original_stream"] == sub.backfill_stream


class TestTraceEvents:
    """Each test gives the engine's trace emitter a Redis stand-in and reads its traces.

    The real trace emitter writes to Redis.
    """

    @pytest.mark.asyncio
    async def test_message_nacked_trace_on_retry(self, test_domain, broker):
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=3)
        redis = _attach_recording_redis(sub.engine.emitter)
        identifier = _deliver(sub, {"data": "x"})

        await sub.handle_failed_message(identifier, {"data": "x"})

        [trace] = redis.traces()
        assert trace["event"] == "message.nacked"
        assert trace["stream"] == "test_stream"
        assert trace["message_id"] == identifier
        assert trace["status"] == "retry"
        assert trace["metadata"]["retry_count"] == 1
        assert trace["metadata"]["max_retries"] == 3

    @pytest.mark.asyncio
    async def test_message_dlq_trace_on_exhaustion(self, test_domain, broker):
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=1)
        redis = _attach_recording_redis(sub.engine.emitter)
        identifier = _deliver(sub, {"data": "x"})

        await sub.handle_failed_message(identifier, {"data": "x"})

        [trace] = redis.traces()
        assert trace["event"] == "message.dlq"
        assert trace["stream"] == "test_stream"
        assert trace["metadata"]["dlq_stream"] == "test_stream:dlq"

    @pytest.mark.asyncio
    async def test_message_acked_trace_on_success(self, test_domain, broker):
        sub = _make_subscription(test_domain, SucceedingHandler)
        redis = _attach_recording_redis(sub.engine.emitter)
        msg = Message.from_domain_object(
            StreamTestEvent(test_id=str(uuid4()), message="test")
        )
        identifier = _deliver(sub, msg.to_dict())

        await sub._acknowledge_message(identifier, message=msg, stream="test_stream")

        [trace] = redis.traces()
        assert trace["event"] == "message.acked"
        assert trace["stream"] == "test_stream"
        assert trace["handler"] == "SucceedingHandler"


class TestDeserializationDLQ:
    @pytest.mark.asyncio
    async def test_invalid_payload_moves_to_dlq(self, test_domain, broker):
        sub = _make_subscription(test_domain, SucceedingHandler)
        payload = {"corrupt": "data", "extra": 42}
        identifier = _deliver(sub, payload)

        result = await sub._deserialize_message(identifier, payload, "test_stream")

        assert result is None
        [dlq_msg] = _dlq(sub, "test_stream:dlq")
        assert dlq_msg["corrupt"] == "data"
        assert dlq_msg["extra"] == 42
        assert "_dlq_metadata" in dlq_msg
        assert sub.retry_counts == {}
        assert _in_flight(sub, "test_stream") == 0

    @pytest.mark.asyncio
    async def test_invalid_payload_is_acked_after_the_dlq_move(
        self, test_domain, broker
    ):
        sub = _make_subscription(test_domain, SucceedingHandler)
        identifier = _deliver(sub, {"corrupt": "data"})

        processed = await sub.process_batch([(identifier, {"corrupt": "data"})])

        assert processed == 0
        assert _in_flight(sub, "test_stream") == 0
        assert _read_ids(sub) == []
        [dlq_msg] = _dlq(sub, "test_stream:dlq")
        assert dlq_msg["corrupt"] == "data"

    @pytest.mark.asyncio
    async def test_invalid_backfill_payload_is_acked_on_the_backfill_stream(
        self, test_domain, broker
    ):
        sub = _make_subscription(test_domain, SucceedingHandler, lanes_enabled=True)
        identifier = _deliver(sub, {"corrupt": "data"}, stream=sub.backfill_stream)

        await sub.process_batch(
            [(identifier, {"corrupt": "data"})], stream=sub.backfill_stream
        )

        assert _in_flight(sub, sub.backfill_stream) == 0
        assert _read_ids(sub, sub.backfill_stream) == []
        assert len(_dlq(sub, sub.backfill_dlq_stream)) == 1
        assert _dlq(sub, sub.dlq_stream) == []

    @pytest.mark.asyncio
    async def test_invalid_payload_is_acked_when_dlq_disabled(
        self, test_domain, broker
    ):
        sub = _make_subscription(test_domain, SucceedingHandler, enable_dlq=False)
        identifier = _deliver(sub, {"corrupt": "data"})

        await sub.process_batch([(identifier, {"corrupt": "data"})])

        # A read registers the stream it reads. This check therefore runs before
        # the DLQ read.
        assert _streams(sub) == {"test_stream"}
        assert _in_flight(sub, "test_stream") == 0
        assert _read_ids(sub) == []

    @pytest.mark.asyncio
    async def test_invalid_payload_is_held_when_the_dlq_publish_fails(
        self, test_domain, broker, monkeypatch
    ):
        sub = _make_subscription(test_domain, SucceedingHandler)
        identifier = _deliver(sub, {"corrupt": "data"})
        _publish_fails(broker, monkeypatch)

        await sub.process_batch([(identifier, {"corrupt": "data"})])

        assert _read_ids(sub) == [identifier]

    @pytest.mark.asyncio
    async def test_invalid_backfill_payload_is_held_on_the_backfill_stream(
        self, test_domain, broker, monkeypatch
    ):
        sub = _make_subscription(test_domain, SucceedingHandler, lanes_enabled=True)
        identifier = _deliver(sub, {"corrupt": "data"}, stream=sub.backfill_stream)
        _publish_fails(broker, monkeypatch)

        await sub.process_batch(
            [(identifier, {"corrupt": "data"})], stream=sub.backfill_stream
        )

        assert _read_ids(sub, sub.backfill_stream) == [identifier]

    @pytest.mark.asyncio
    async def test_invalid_metadata_reaches_the_dlq_once_and_is_acked(
        self, test_domain, broker, caplog
    ):
        """A DLQ move that publishes counts as done when the trace step fails.

        ``{"metadata": "x"}`` makes the ``message.dlq`` trace step raise after
        the DLQ publish succeeded.
        """
        sub = _make_subscription(test_domain, SucceedingHandler)
        payload = {"metadata": "x"}
        identifier = _deliver(sub, payload)

        with caplog.at_level(logging.ERROR):
            await sub.process_batch([(identifier, payload)])

        assert f"Failed to record the DLQ move of message {identifier}" in caplog.text
        assert _in_flight(sub, "test_stream") == 0
        assert _read_ids(sub) == []
        [dlq_msg] = _dlq(sub, "test_stream:dlq")
        assert dlq_msg["metadata"] == "x"

    @pytest.mark.asyncio
    async def test_invalid_payload_without_a_stream_is_acked_on_the_primary_stream(
        self, test_domain, broker
    ):
        sub = _make_subscription(test_domain, SucceedingHandler, enable_dlq=False)
        identifier = _deliver(sub, {"corrupt": "data"})

        await sub._deserialize_message(identifier, {"corrupt": "data"})

        assert _in_flight(sub, "test_stream") == 0

    @pytest.mark.asyncio
    async def test_failed_dlq_publish_backs_off_before_the_nack(
        self, test_domain, broker, monkeypatch
    ):
        sub = _make_subscription(
            test_domain, SucceedingHandler, retry_delay_seconds=0.25
        )
        identifier = _deliver(sub, {"corrupt": "data"})
        _publish_fails(broker, monkeypatch)

        calls: list[tuple] = []

        async def fake_sleep(delay):
            calls.append(("sleep", delay))

        real_nack = broker.nack

        def nack(stream, identifier, consumer_group):
            calls.append(("nack", identifier))
            return real_nack(stream, identifier, consumer_group)

        monkeypatch.setattr(
            "protean.server.subscription.stream_subscription.asyncio.sleep",
            fake_sleep,
        )
        monkeypatch.setattr(broker, "nack", nack)

        await sub.process_batch([(identifier, {"corrupt": "data"})])

        assert calls == [("sleep", 0.25), ("nack", identifier)]

    @pytest.mark.asyncio
    async def test_failed_ack_after_the_dlq_move_is_logged(
        self, test_domain, broker, monkeypatch, caplog
    ):
        sub = _make_subscription(test_domain, SucceedingHandler)
        identifier = _deliver(sub, {"corrupt": "data"})
        monkeypatch.setattr(broker, "ack", MagicMock(return_value=False))

        with caplog.at_level(logging.WARNING):
            await sub.process_batch([(identifier, {"corrupt": "data"})])

        assert f"Failed to ACK message {identifier} after the DLQ step" in caplog.text

    @pytest.mark.asyncio
    async def test_valid_message_after_an_invalid_one_is_processed(
        self, test_domain, broker
    ):
        sub = _make_subscription(test_domain, SucceedingHandler)
        event = StreamTestEvent(test_id=str(uuid4()), message="ok")
        valid = Message.from_domain_object(event).to_dict()
        sub.broker.publish("test_stream", {"corrupt": "data"})
        sub.broker.publish("test_stream", valid)
        batch = sub.broker.read("test_stream", sub.consumer_group, 10)
        assert len(batch) == 2

        await sub.process_batch(batch)

        assert _in_flight(sub, "test_stream") == 0
        assert len(_dlq(sub, "test_stream:dlq")) == 1


class TestDLQDisabled:
    @pytest.mark.asyncio
    async def test_exhaust_retries_still_acks_when_dlq_disabled(
        self, test_domain, broker
    ):
        """Without a DLQ, an exhausted message is ACKed to clear it from pending.

        ``move_to_dlq`` does nothing and returns True, so the caller ACKs the
        discarded message.
        """
        sub = _make_subscription(
            test_domain, AlwaysFailingHandler, max_retries=1, enable_dlq=False
        )
        identifier = _deliver(sub, {"data": "x"})

        assert await sub.move_to_dlq(identifier, {"data": "x"}) is True
        await sub.handle_failed_message(identifier, {"data": "x"})

        # A read registers the stream it reads. This check therefore runs before
        # the DLQ read.
        assert _streams(sub) == {"test_stream"}
        assert _dlq(sub, "test_stream:dlq") == []
        assert _read_ids(sub) == []
        assert _in_flight(sub, "test_stream") == 0
        assert sub.retry_counts == {}


class TestDLQPublishFailure:
    @pytest.mark.asyncio
    async def test_message_reaches_dlq_after_transient_publish_failure(
        self, test_domain, broker, monkeypatch, caplog
    ):
        """After a failed DLQ publish, the subscription NACKs the message and keeps its retry count.

        The broker then redelivers the message. When the DLQ publish succeeds on
        the redelivery, the message moves to the DLQ and is ACKed (#1263).
        """
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=1)
        identifier = _deliver(sub, {"data": "x"})
        _publish_fails(broker, monkeypatch, times=1)

        with caplog.at_level(logging.ERROR):
            await sub.handle_failed_message(identifier, {"data": "x"})

        assert f"Failed to move message {identifier} to DLQ" in caplog.text
        assert f"test_stream:{identifier}" in sub.retry_counts
        assert _read_ids(sub) == [identifier]

        await sub.handle_failed_message(identifier, {"data": "x"})
        assert len(_dlq(sub, "test_stream:dlq")) == 1
        assert sub.retry_counts == {}
        assert _read_ids(sub) == []

    @pytest.mark.asyncio
    async def test_dlq_publish_failure_backs_off_before_holding(
        self, test_domain, broker, monkeypatch
    ):
        """The hold NACK after exhausted retries waits ``retry_delay_seconds`` first.

        The stream poll loop re-reads pending entries with no delay between
        polls. Without the wait, the subscription would retry an unavailable DLQ
        at poll speed.
        """
        sub = _make_subscription(
            test_domain, AlwaysFailingHandler, max_retries=1, retry_delay_seconds=0.25
        )
        identifier = _deliver(sub, {"data": "x"})
        _publish_fails(broker, monkeypatch)

        sleeps: list[float] = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        monkeypatch.setattr(
            "protean.server.subscription.stream_subscription.asyncio.sleep",
            fake_sleep,
        )

        await sub.handle_failed_message(identifier, {"data": "x"})

        assert 0.25 in sleeps
        assert _read_ids(sub) == [identifier]

    @pytest.mark.asyncio
    async def test_backfill_dlq_publish_failure_holds_on_backfill_stream(
        self, test_domain, broker, monkeypatch
    ):
        sub = _make_subscription(
            test_domain, AlwaysFailingHandler, max_retries=1, lanes_enabled=True
        )
        identifier = _deliver(sub, {"data": "x"}, stream=sub.backfill_stream)
        _publish_fails(broker, monkeypatch)

        await sub.handle_failed_message(
            identifier, {"data": "x"}, stream=sub.backfill_stream
        )

        assert _read_ids(sub, sub.backfill_stream) == [identifier]
        assert f"{sub.backfill_stream}:{identifier}" in sub.retry_counts

    @pytest.mark.asyncio
    async def test_nack_failure_after_dlq_failure_is_logged(
        self, test_domain, broker, monkeypatch, caplog
    ):
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=1)
        identifier = _deliver(sub, {"data": "x"})
        _publish_fails(broker, monkeypatch)
        monkeypatch.setattr(broker, "nack", MagicMock(return_value=False))

        with caplog.at_level(logging.WARNING):
            await sub.handle_failed_message(identifier, {"data": "x"})

        assert _in_flight(sub, "test_stream") == 1
        assert (
            f"Failed to NACK message {identifier} after a failed DLQ publish"
            in caplog.text
        )

    @pytest.mark.asyncio
    async def test_failed_ack_after_the_dlq_move_is_logged(
        self, test_domain, broker, monkeypatch, caplog
    ):
        sub = _make_subscription(test_domain, AlwaysFailingHandler, max_retries=1)
        identifier = _deliver(sub, {"data": "x"})
        monkeypatch.setattr(broker, "ack", MagicMock(return_value=False))

        with caplog.at_level(logging.WARNING):
            await sub.handle_failed_message(identifier, {"data": "x"})

        assert f"Failed to ACK message {identifier} after the DLQ step" in caplog.text


class TestConfiguration:
    def test_default_config_values(self, test_domain):
        engine = Engine(test_domain, test_mode=True)
        sub = StreamSubscription(
            engine=engine, stream_category="orders", handler=SucceedingHandler
        )

        assert sub.max_retries == 3
        assert sub.retry_delay_seconds == 1.0
        assert sub.enable_dlq is True
        assert sub.dlq_stream == "orders:dlq"
        assert sub.backfill_dlq_stream == "orders:backfill:dlq"

    def test_constructor_overrides(self, test_domain):
        engine = Engine(test_domain, test_mode=True)
        sub = StreamSubscription(
            engine=engine,
            stream_category="test",
            handler=SucceedingHandler,
            max_retries=10,
            retry_delay_seconds=5.0,
            enable_dlq=False,
        )

        assert sub.max_retries == 10
        assert sub.retry_delay_seconds == 5.0
        assert sub.enable_dlq is False
