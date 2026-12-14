"""The tests marked ``redis`` need a running Redis server.

The edge-case tests use the inline broker.
"""

import json
import logging
import time

import pytest
import redis

from protean.domain import Domain
from protean.server.tracing import (
    _SUBSCRIBER_CHECK_TTL,
    TRACE_CHANNEL,
    TraceEmitter,
)
from tests.shared import initialize_domain


@pytest.fixture
def redis_domain():
    domain = initialize_domain(name="Emitter Tests", root_path=__file__)
    domain.init(traverse=False)

    with domain.domain_context():
        yield domain


@pytest.mark.redis
class TestEmitterInitialization:
    def test_lazy_initialization(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        assert emitter._initialized is False
        assert emitter._redis is None

    def test_ensure_initialized_returns_true_with_redis(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        result = emitter._ensure_initialized()
        assert result is True
        assert emitter._redis is not None
        assert emitter._initialized is True

    def test_ensure_initialized_idempotent(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()
        redis_ref = emitter._redis
        emitter._ensure_initialized()
        assert emitter._redis is redis_ref

    def test_domain_name_captured(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        assert emitter._domain_name == redis_domain.name


@pytest.mark.redis
class TestEmitterSubscriberCheck:
    def test_check_subscribers_detects_subscriber(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        baseline = emitter._redis.pubsub_numsub(TRACE_CHANNEL)
        baseline_count = baseline[0][1] if baseline else 0

        pubsub = emitter._redis.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        try:
            # A zero last-check time expires the cached subscriber check.
            emitter._last_subscriber_check = 0.0
            assert emitter._check_subscribers() is True

            after = emitter._redis.pubsub_numsub(TRACE_CHANNEL)
            assert after[0][1] > baseline_count
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()

        emitter._last_subscriber_check = 0.0
        after_unsub = emitter._redis.pubsub_numsub(TRACE_CHANNEL)
        unsub_count = after_unsub[0][1] if after_unsub else 0
        assert unsub_count == baseline_count

    def test_check_subscribers_caches_result(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        emitter._check_subscribers()
        first_check_time = emitter._last_subscriber_check

        emitter._check_subscribers()
        assert emitter._last_subscriber_check == first_check_time

    def test_check_subscribers_refreshes_after_interval(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        emitter._check_subscribers()
        first_check_time = emitter._last_subscriber_check

        emitter._last_subscriber_check = time.monotonic() - _SUBSCRIBER_CHECK_TTL - 1

        emitter._check_subscribers()
        assert emitter._last_subscriber_check > first_check_time


@pytest.mark.redis
class TestEmitterEmit:
    def test_emit_publishes_when_subscriber_present(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        pubsub = emitter._redis.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        # The first message on a new subscription is the subscribe confirmation.
        pubsub.get_message(timeout=1.0)

        try:
            # Expiring the cached subscriber check makes the emitter see the new subscriber.
            emitter._last_subscriber_check = 0.0

            emitter.emit(
                event="handler.completed",
                stream="test::user",
                message_id="msg-456",
                message_type="UserRegistered",
                handler="UserHandler",
                duration_ms=12.5,
            )

            message = pubsub.get_message(timeout=2.0)
            assert message is not None
            assert message["type"] == "message"

            data = json.loads(message["data"])
            assert data["event"] == "handler.completed"
            assert data["domain"] == redis_domain.name
            assert data["stream"] == "test::user"
            assert data["message_id"] == "msg-456"
            assert data["message_type"] == "UserRegistered"
            assert data["handler"] == "UserHandler"
            assert data["duration_ms"] == 12.5
            assert data["timestamp"] != ""
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()

    def test_emit_swallows_exceptions(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        # With these two values set, the emitter skips the subscriber check and calls ``publish``.
        emitter._has_subscribers = True
        emitter._last_subscriber_check = time.monotonic()

        original_redis = emitter._redis

        class BrokenRedis:
            def publish(self, *args, **kwargs):
                raise ConnectionError("Redis is down")

            def pubsub_numsub(self, *args):
                return [(TRACE_CHANNEL, 1)]

        emitter._redis = BrokenRedis()

        try:
            emitter.emit(
                event="handler.started",
                stream="test",
                message_id="123",
                message_type="Foo",
            )
        finally:
            emitter._redis = original_redis

    def test_emit_includes_metadata(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        pubsub = emitter._redis.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        pubsub.get_message(timeout=1.0)

        try:
            emitter._last_subscriber_check = 0.0

            emitter.emit(
                event="message.dlq",
                stream="test::order",
                message_id="msg-789",
                message_type="OrderPlaced",
                status="error",
                metadata={"dlq_stream": "test::order-dlq", "retry_count": 3},
            )

            message = pubsub.get_message(timeout=2.0)
            data = json.loads(message["data"])
            assert data["metadata"]["dlq_stream"] == "test::order-dlq"
            assert data["metadata"]["retry_count"] == 3
            assert data["status"] == "error"
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()


@pytest.mark.redis
class TestEmitterWorkerIdPropagation:
    def test_emit_includes_worker_id_in_published_trace(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        pubsub = emitter._redis.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        pubsub.get_message(timeout=1.0)

        try:
            emitter._last_subscriber_check = 0.0

            emitter.emit(
                event="handler.completed",
                stream="test::order",
                message_id="msg-w1",
                message_type="OrderPlaced",
                handler="OrderProjector",
                duration_ms=8.0,
                worker_id="OrderProjector-host1-1234-abcdef",
            )

            message = pubsub.get_message(timeout=2.0)
            assert message is not None
            data = json.loads(message["data"])
            assert data["worker_id"] == "OrderProjector-host1-1234-abcdef"
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()

    def test_emit_worker_id_defaults_to_none_in_published_trace(self, redis_domain):
        emitter = TraceEmitter(redis_domain)
        emitter._ensure_initialized()

        pubsub = emitter._redis.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        pubsub.get_message(timeout=1.0)

        try:
            emitter._last_subscriber_check = 0.0

            emitter.emit(
                event="handler.started",
                stream="test::user",
                message_id="msg-w2",
                message_type="UserRegistered",
            )

            message = pubsub.get_message(timeout=2.0)
            assert message is not None
            data = json.loads(message["data"])
            assert data["worker_id"] is None
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()

    def test_emit_persists_worker_id_to_trace_stream(self, redis_domain):
        """The dashboard reads trace history from the Redis trace stream."""
        from protean.server.tracing import TRACE_STREAM

        emitter = TraceEmitter(redis_domain, trace_retention_days=1)
        emitter._ensure_initialized()

        emitter._redis.delete(TRACE_STREAM)

        emitter.emit(
            event="handler.completed",
            stream="test::order",
            message_id="msg-persist-w",
            message_type="OrderPlaced",
            handler="OrderProjector",
            worker_id="OrderProjector-pod42-9999-aabb00",
        )

        entries = emitter._redis.xrange(TRACE_STREAM)
        assert len(entries) >= 1
        last_entry = entries[-1]
        data_raw = last_entry[1].get(b"data") or last_entry[1].get("data")
        if isinstance(data_raw, bytes):
            data_raw = data_raw.decode("utf-8")
        data = json.loads(data_raw)
        assert data["worker_id"] == "OrderProjector-pod42-9999-aabb00"


@pytest.fixture
def inline_domain():
    """Domain on the inline broker, which has no Redis connection."""
    domain = Domain(name="Emitter Edge Cases")
    domain.config["brokers"]["default"] = {"provider": "inline"}
    domain._initialize()
    domain.init(traverse=False)

    with domain.domain_context():
        yield domain


@pytest.mark.no_test_domain
class TestEmitterInitializationEdgeCases:
    def test_ensure_initialized_handles_broker_exception(
        self, inline_domain, monkeypatch
    ):
        def _unavailable(name):
            raise RuntimeError("broker unavailable")

        monkeypatch.setattr(inline_domain.brokers, "get", _unavailable)

        emitter = TraceEmitter(inline_domain)
        result = emitter._ensure_initialized()

        assert result is False
        # The emitter records the failed attempt and never retries.
        assert emitter._initialized is True
        assert emitter._redis is None

    def test_ensure_initialized_handles_missing_redis_client(self, inline_domain):
        connection = inline_domain.brokers.get("default").get_connection()
        assert not isinstance(connection, redis.Redis)

        emitter = TraceEmitter(inline_domain)
        result = emitter._ensure_initialized()

        assert result is False
        assert emitter._initialized is True
        assert emitter._redis is None

    def test_subscriber_check_failure_is_logged_and_reads_as_none(
        self, inline_domain, caplog, monkeypatch
    ):
        # The empty constructor skips ``redis.Redis.__init__``, so the stand-in opens no
        # connection. The emitter still accepts it as a Redis client.
        class DroppedRedis(redis.Redis):
            def __init__(self):
                pass

            def pubsub_numsub(self, channel):
                raise ConnectionError("Redis is down")

        # The inline broker stands in for a Redis broker whose connection dropped.
        dropped = DroppedRedis()
        monkeypatch.setattr(
            inline_domain.brokers.get("default")._adapter,
            "get_connection",
            lambda: dropped,
        )

        emitter = TraceEmitter(inline_domain)
        with caplog.at_level(logging.DEBUG, logger="protean.server.tracing"):
            result = emitter._check_subscribers()

        assert result is False
        assert (
            "TraceEmitter: subscriber check failed (Redis is down)" in caplog.messages
        )


class _RecordingRedis:
    def __init__(self):
        self.calls = []

    def pubsub_numsub(self, channel):
        return [(channel, 0)]

    def publish(self, channel, payload):
        self.calls.append("publish")

    def xadd(self, stream, fields, minid, approximate):
        self.calls.append("xadd")


@pytest.mark.no_test_domain
class TestEmitWithoutSubscribers:
    @pytest.mark.parametrize(
        ("retention_days", "expected_calls"), [(0, []), (7, ["xadd"])]
    )
    def test_emit_publishes_nothing_without_a_subscriber(
        self, inline_domain, retention_days, expected_calls
    ):
        emitter = TraceEmitter(inline_domain, trace_retention_days=retention_days)
        recording = _RecordingRedis()
        emitter._initialized = True
        emitter._redis = recording

        emitter.emit(
            event="handler.started",
            stream="test::user",
            message_id="abc-123",
            message_type="UserRegistered",
        )

        assert recording.calls == expected_calls
