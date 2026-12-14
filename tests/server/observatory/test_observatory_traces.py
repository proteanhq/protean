import contextlib
import json
import logging
import time
from unittest.mock import MagicMock, patch

import pytest
import redis
from fastapi.testclient import TestClient

from protean import Domain
from protean.server._redis import redis_client
from protean.server.observatory import Observatory
from protean.server.tracing import (
    DEFAULT_TRACE_RETENTION_DAYS,
    TRACE_CHANNEL,
    TRACE_STREAM,
    MessageTrace,
    TraceEmitter,
)
from tests.shared import initialize_domain


@pytest.fixture(autouse=True)
def test_domain(request):
    if "no_test_domain" in request.keywords:
        yield
    else:
        domain = initialize_domain(name="Observatory Trace Tests", root_path=__file__)
        domain.init(traverse=False)

        with domain.domain_context():
            yield domain


@pytest.fixture
def observatory(test_domain):
    return Observatory(domains=[test_domain])


@pytest.fixture
def client(observatory):
    return TestClient(observatory.app)


@pytest.fixture
def redis_conn(test_domain):
    with test_domain.domain_context():
        broker = test_domain.brokers.get("default")
        conn = redis_client(broker)
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.delete(TRACE_STREAM)
            yield conn
            with contextlib.suppress(Exception):
                conn.delete(TRACE_STREAM)
        else:
            pytest.skip("Redis broker not available")


def _seed_traces(redis_conn, traces: list[dict]) -> None:
    for trace in traces:
        redis_conn.xadd(TRACE_STREAM, {"data": json.dumps(trace)})


def _make_trace(
    event: str = "handler.completed",
    domain: str = "test",
    stream: str = "test::entity",
    message_id: str = "msg-001",
    message_type: str = "TestEvent",
    status: str = "ok",
    handler: str = "TestHandler",
    duration_ms: float | None = 10.0,
    error: str | None = None,
    payload: dict | None = None,
) -> dict:
    trace = {
        "event": event,
        "domain": domain,
        "stream": stream,
        "message_id": message_id,
        "message_type": message_type,
        "status": status,
        "handler": handler,
        "duration_ms": duration_ms,
        "error": error,
        "metadata": {},
        "payload": payload,
        "timestamp": "2026-01-15T10:00:00+00:00",
    }
    return trace


class TestMessageTrace:
    def test_to_json_serializes_all_fields(self):
        trace = MessageTrace(
            event="handler.completed",
            domain="test",
            stream="test::entity",
            message_id="msg-001",
            message_type="TestEvent",
            status="ok",
            handler="TestHandler",
            duration_ms=12.5,
        )
        data = json.loads(trace.to_json())
        assert data["event"] == "handler.completed"
        assert data["domain"] == "test"
        assert data["duration_ms"] == 12.5
        assert data["handler"] == "TestHandler"

    def test_auto_populates_timestamp(self):
        trace = MessageTrace(
            event="test",
            domain="d",
            stream="s",
            message_id="m",
            message_type="t",
            status="ok",
        )
        assert trace.timestamp != ""
        assert "T" in trace.timestamp  # ISO 8601


@pytest.mark.redis
class TestTraceEmitterPersistence:
    def test_emitter_defaults_to_persistence_enabled(self, test_domain):
        emitter = TraceEmitter(test_domain)
        assert emitter._persist is True
        assert emitter._retention_ms == DEFAULT_TRACE_RETENTION_DAYS * 86_400_000

    def test_emitter_persistence_disabled_when_zero(self, test_domain):
        emitter = TraceEmitter(test_domain, trace_retention_days=0)
        assert emitter._persist is False

    def test_emit_writes_to_stream(self, test_domain, redis_conn):
        emitter = TraceEmitter(test_domain, trace_retention_days=1)
        emitter.emit(
            event="handler.completed",
            stream="test::entity",
            message_id="msg-001",
            message_type="TestEvent",
            handler="TestHandler",
            duration_ms=15.0,
        )

        entries = redis_conn.xrange(TRACE_STREAM)
        assert len(entries) >= 1

        _, fields = entries[-1]
        data_raw = fields.get(b"data") or fields.get("data")
        if isinstance(data_raw, bytes):
            data_raw = data_raw.decode("utf-8")
        trace = json.loads(data_raw)
        assert trace["event"] == "handler.completed"
        assert trace["message_id"] == "msg-001"
        assert trace["handler"] == "TestHandler"
        assert trace["duration_ms"] == 15.0

    def test_emit_uses_minid_trimming(self, test_domain, redis_conn):
        emitter = TraceEmitter(test_domain, trace_retention_days=7)
        emitter._ensure_initialized()
        seven_days_ms = 7 * 86_400_000

        earliest = int(time.time() * 1000) - seven_days_ms
        with patch.object(emitter._redis, "xadd", wraps=emitter._redis.xadd) as xadd:
            for i in range(10):
                emitter.emit(
                    event="handler.completed",
                    stream="test::entity",
                    message_id=f"msg-{i:03d}",
                    message_type="TestEvent",
                )
        latest = int(time.time() * 1000) - seven_days_ms

        assert xadd.call_count == 10
        for call in xadd.call_args_list:
            assert "maxlen" not in call.kwargs
            assert call.kwargs["approximate"] is True
            assert earliest <= int(call.kwargs["minid"]) <= latest

        # Every entry falls inside the 7-day window, so MINID trimming keeps all 10.
        stream_len = redis_conn.xlen(TRACE_STREAM)
        assert stream_len == 10

    def test_emit_writes_when_retention_reaches_before_the_epoch(
        self, test_domain, redis_conn
    ):
        # 36500 days reaches before 1970, so the emitter has to clamp MINID at 0.
        emitter = TraceEmitter(test_domain, trace_retention_days=36500)
        emitter.emit(
            event="handler.completed",
            stream="test::entity",
            message_id="msg-forever",
            message_type="TestEvent",
        )

        entries = redis_conn.xrange(TRACE_STREAM)
        assert len(entries) == 1
        _, fields = entries[0]
        data_raw = fields.get(b"data") or fields.get("data")
        if isinstance(data_raw, bytes):
            data_raw = data_raw.decode("utf-8")
        assert json.loads(data_raw)["message_id"] == "msg-forever"

    def test_emit_does_not_write_when_persistence_disabled(
        self, test_domain, redis_conn
    ):
        emitter = TraceEmitter(test_domain, trace_retention_days=0)
        emitter.emit(
            event="handler.completed",
            stream="test::entity",
            message_id="msg-001",
            message_type="TestEvent",
        )

        stream_len = redis_conn.xlen(TRACE_STREAM)
        assert stream_len == 0

    def test_emit_skips_persist_when_retention_zero_but_publishes_to_subscribers(
        self, test_domain, redis_conn
    ):
        # The emitter publishes only when the channel has a subscriber.
        pubsub = redis_conn.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        # The first message is the subscribe confirmation.
        pubsub.get_message(timeout=1)

        try:
            emitter = TraceEmitter(test_domain, trace_retention_days=0)
            # A zero timestamp makes the emitter check the subscriber count again.
            emitter._last_subscriber_check = 0.0

            emitter.emit(
                event="handler.completed",
                stream="test::entity",
                message_id="msg-no-persist",
                message_type="TestEvent",
            )

            stream_len = redis_conn.xlen(TRACE_STREAM)
            assert stream_len == 0

            msg = pubsub.get_message(timeout=2)
            assert msg is not None
            assert msg["type"] == "message"
            data = json.loads(msg["data"])
            assert data["message_id"] == "msg-no-persist"
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()

    def test_emit_publishes_to_pubsub_when_subscribers_exist(
        self, test_domain, redis_conn
    ):
        # The emitter publishes only when the trace channel has a subscriber.
        pubsub = redis_conn.pubsub()
        pubsub.subscribe(TRACE_CHANNEL)
        # The first message on the channel is the subscribe confirmation.
        pubsub.get_message(timeout=1)

        try:
            emitter = TraceEmitter(test_domain, trace_retention_days=1)
            # A zero timestamp forces a fresh subscriber check.
            emitter._last_subscriber_check = 0.0

            emitter.emit(
                event="handler.completed",
                stream="test::entity",
                message_id="msg-pubsub",
                message_type="TestEvent",
            )

            msg = pubsub.get_message(timeout=2)
            assert msg is not None
            assert msg["type"] == "message"
            data = json.loads(msg["data"])
            assert data["message_id"] == "msg-pubsub"
        finally:
            pubsub.unsubscribe(TRACE_CHANNEL)
            pubsub.close()

    def test_emit_writes_payload_to_stream(self, test_domain, redis_conn):
        emitter = TraceEmitter(test_domain, trace_retention_days=1)
        test_payload = {"order_id": "abc-123", "items": [{"sku": "X1", "qty": 2}]}

        emitter.emit(
            event="outbox.published",
            stream="test::order",
            message_id="msg-payload",
            message_type="OrderPlaced",
            payload=test_payload,
        )

        entries = redis_conn.xrange(TRACE_STREAM)
        assert len(entries) >= 1

        _, fields = entries[-1]
        data_raw = fields.get(b"data") or fields.get("data")
        if isinstance(data_raw, bytes):
            data_raw = data_raw.decode("utf-8")
        trace = json.loads(data_raw)
        assert trace["payload"] == test_payload

    def test_emit_writes_null_payload_when_not_provided(self, test_domain, redis_conn):
        emitter = TraceEmitter(test_domain, trace_retention_days=1)

        emitter.emit(
            event="handler.completed",
            stream="test::entity",
            message_id="msg-no-payload",
            message_type="TestEvent",
        )

        entries = redis_conn.xrange(TRACE_STREAM)
        assert len(entries) >= 1

        _, fields = entries[-1]
        data_raw = fields.get(b"data") or fields.get("data")
        if isinstance(data_raw, bytes):
            data_raw = data_raw.decode("utf-8")
        trace = json.loads(data_raw)
        assert trace["payload"] is None


@pytest.mark.redis
class TestTracesEndpoint:
    def test_traces_returns_empty_when_no_data(self, client, redis_conn):
        response = client.get("/api/traces")
        assert response.status_code == 200
        data = response.json()
        assert data["traces"] == []
        assert data["count"] == 0

    def test_traces_returns_seeded_data(self, client, redis_conn):
        traces = [
            _make_trace(event="outbox.published", message_id="msg-001"),
            _make_trace(event="handler.started", message_id="msg-001"),
            _make_trace(event="handler.completed", message_id="msg-001"),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces")
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 3
        # XREVRANGE returns the newest entry first.
        assert data["traces"][0]["event"] == "handler.completed"
        assert data["traces"][2]["event"] == "outbox.published"

    def test_traces_respects_count_limit(self, client, redis_conn):
        traces = [_make_trace(message_id=f"msg-{i}") for i in range(5)]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces?count=2")
        data = response.json()
        assert data["count"] == 2
        assert len(data["traces"]) == 2

    def test_traces_filters_by_domain(self, client, redis_conn):
        traces = [
            _make_trace(domain="identity", message_id="msg-1"),
            _make_trace(domain="catalogue", message_id="msg-2"),
            _make_trace(domain="identity", message_id="msg-3"),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces?domain=identity")
        data = response.json()
        assert data["count"] == 2
        for t in data["traces"]:
            assert t["domain"] == "identity"

    def test_traces_filters_by_stream(self, client, redis_conn):
        traces = [
            _make_trace(stream="test::order", message_id="msg-1"),
            _make_trace(stream="test::customer", message_id="msg-2"),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces?stream=test::order")
        data = response.json()
        assert data["count"] == 1
        assert data["traces"][0]["stream"] == "test::order"

    def test_traces_filters_by_event(self, client, redis_conn):
        traces = [
            _make_trace(event="handler.completed", message_id="msg-1"),
            _make_trace(event="handler.failed", message_id="msg-2", status="error"),
            _make_trace(event="handler.completed", message_id="msg-3"),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces?event=handler.failed")
        data = response.json()
        assert data["count"] == 1
        assert data["traces"][0]["event"] == "handler.failed"

    def test_traces_includes_stream_id(self, client, redis_conn):
        _seed_traces(redis_conn, [_make_trace()])

        response = client.get("/api/traces")
        data = response.json()
        assert "_stream_id" in data["traces"][0]
        # A Redis stream ID has the form <timestamp>-<sequence>.
        assert "-" in data["traces"][0]["_stream_id"]

    def test_delete_traces_clears_stream(self, client, redis_conn):
        _seed_traces(redis_conn, [_make_trace(), _make_trace(message_id="msg-2")])
        assert redis_conn.xlen(TRACE_STREAM) == 2

        response = client.delete("/api/traces")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

        assert redis_conn.xlen(TRACE_STREAM) == 0

        response = client.get("/api/traces")
        assert response.json()["count"] == 0

    def test_delete_traces_when_already_empty(self, client, redis_conn):
        response = client.delete("/api/traces")
        assert response.status_code == 200


@pytest.mark.redis
class TestTracesStatsEndpoint:
    def test_stats_returns_empty_when_no_data(self, client, redis_conn):
        response = client.get("/api/traces/stats?window=5m")
        assert response.status_code == 200
        data = response.json()
        assert data["window"] == "5m"
        assert data["total"] == 0
        assert data["error_count"] == 0
        assert data["error_rate"] == 0.0
        assert data["avg_latency_ms"] == 0.0

    def test_stats_counts_events_by_type(self, client, redis_conn):
        # XADD gives each entry an ID from the current time, so every trace falls
        # inside the 5m window.
        traces = [
            _make_trace(event="outbox.published", message_id="msg-1"),
            _make_trace(event="outbox.published", message_id="msg-2"),
            _make_trace(event="handler.completed", message_id="msg-1", duration_ms=10),
            _make_trace(event="handler.completed", message_id="msg-2", duration_ms=20),
            _make_trace(
                event="handler.failed", message_id="msg-3", status="error", error="oops"
            ),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces/stats?window=5m")
        data = response.json()
        assert data["total"] == 5
        assert data["counts"]["outbox.published"] == 2
        assert data["counts"]["handler.completed"] == 2
        assert data["counts"]["handler.failed"] == 1

    def test_stats_computes_error_rate(self, client, redis_conn):
        traces = [
            _make_trace(event="handler.completed", message_id="msg-1"),
            _make_trace(event="handler.completed", message_id="msg-2"),
            _make_trace(event="handler.completed", message_id="msg-3"),
            _make_trace(event="handler.failed", message_id="msg-4", status="error"),
            _make_trace(event="message.dlq", message_id="msg-5", status="error"),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces/stats?window=5m")
        data = response.json()
        assert data["error_count"] == 2
        # 2/5 = 40%
        assert data["error_rate"] == 40.0

    def test_stats_computes_avg_latency(self, client, redis_conn):
        traces = [
            _make_trace(
                event="handler.completed", message_id="msg-1", duration_ms=10.0
            ),
            _make_trace(
                event="handler.completed", message_id="msg-2", duration_ms=30.0
            ),
            # Only handler.completed events count toward latency.
            _make_trace(event="handler.failed", message_id="msg-3", duration_ms=50.0),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces/stats?window=5m")
        data = response.json()
        # (10 + 30) / 2 = 20.0
        assert data["avg_latency_ms"] == 20.0

    def test_stats_rejects_invalid_window(self, client):
        response = client.get("/api/traces/stats?window=10m")
        assert response.status_code == 400
        assert "Invalid window" in response.json()["error"]

    def test_stats_supports_all_windows(self, client, redis_conn):
        for window in ["5m", "15m", "1h", "24h", "7d"]:
            response = client.get(f"/api/traces/stats?window={window}")
            assert response.status_code == 200
            assert response.json()["window"] == window


class TestMessageTracePayload:
    def test_payload_included_when_set(self):
        trace = MessageTrace(
            event="outbox.published",
            domain="test",
            stream="test::order",
            message_id="msg-001",
            message_type="OrderPlaced",
            status="ok",
            payload={"order_id": "abc-123", "total": 99.99},
        )
        data = json.loads(trace.to_json())
        assert data["payload"] == {"order_id": "abc-123", "total": 99.99}

    def test_payload_none_when_not_set(self):
        trace = MessageTrace(
            event="handler.completed",
            domain="test",
            stream="test::entity",
            message_id="msg-001",
            message_type="TestEvent",
            status="ok",
        )
        data = json.loads(trace.to_json())
        assert data["payload"] is None


@pytest.mark.redis
class TestTracesMessageIdFilter:
    def test_filter_by_message_id_returns_matching_traces(self, client, redis_conn):
        traces = [
            _make_trace(
                event="outbox.published", message_id="target-msg", stream="test::order"
            ),
            _make_trace(
                event="handler.completed", message_id="other-msg", stream="test::order"
            ),
            _make_trace(
                event="handler.started", message_id="target-msg", stream="test::order"
            ),
            _make_trace(
                event="handler.completed",
                message_id="target-msg",
                stream="test::order",
                duration_ms=22.0,
            ),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces?message_id=target-msg")
        data = response.json()
        assert data["count"] == 3
        for t in data["traces"]:
            assert t["message_id"] == "target-msg"

    def test_filter_by_message_id_no_match_returns_empty(self, client, redis_conn):
        _seed_traces(redis_conn, [_make_trace(message_id="existing-msg")])

        response = client.get("/api/traces?message_id=nonexistent-msg")
        data = response.json()
        assert data["count"] == 0
        assert data["traces"] == []

    def test_filter_by_message_id_returns_all_lifecycle_events(
        self, client, redis_conn
    ):
        """message_id filter returns all lifecycle events without count limit."""
        traces = [
            _make_trace(event="outbox.published", message_id="lifecycle-msg"),
            _make_trace(event="handler.started", message_id="lifecycle-msg"),
            _make_trace(event="handler.completed", message_id="lifecycle-msg"),
            _make_trace(event="message.acked", message_id="lifecycle-msg"),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces?message_id=lifecycle-msg&count=2")
        data = response.json()
        assert data["count"] == 4


@pytest.mark.redis
class TestTracesPayloadInResponse:
    def test_traces_response_includes_payload(self, client, redis_conn):
        payload_data = {"user_id": "u-123", "email": "test@example.com"}
        traces = [
            _make_trace(
                event="outbox.published",
                message_id="msg-with-payload",
                payload=payload_data,
            ),
        ]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces")
        data = response.json()
        assert data["count"] == 1
        assert data["traces"][0]["payload"] == payload_data

    def test_traces_response_handles_null_payload(self, client, redis_conn):
        traces = [_make_trace(event="handler.completed", message_id="msg-no-payload")]
        _seed_traces(redis_conn, traces)

        response = client.get("/api/traces")
        data = response.json()
        assert data["count"] == 1
        assert data["traces"][0]["payload"] is None


@pytest.fixture
def no_redis_client():
    """Return a client for a domain on the inline broker, which has no Redis."""
    domain = Domain(name="No Redis", config={})
    domain.init(traverse=False)
    return TestClient(Observatory(domains=[domain]).app)


@pytest.fixture
def fake_redis(test_domain):
    fake = MagicMock(spec=redis.Redis)
    test_domain.brokers.get("default")._adapter.redis_instance = fake
    return fake


class TestTracesEndpointNoRedis:
    @pytest.mark.no_test_domain
    def test_traces_returns_503_when_no_redis(self, no_redis_client):
        response = no_redis_client.get("/api/traces")
        assert response.status_code == 503
        assert response.json()["error"] == "Redis not available"

    @pytest.mark.no_test_domain
    def test_traces_stats_returns_503_when_no_redis(self, no_redis_client):
        response = no_redis_client.get("/api/traces/stats?window=5m")
        assert response.status_code == 503
        assert response.json()["error"] == "Redis not available"

    @pytest.mark.no_test_domain
    def test_delete_traces_returns_503_when_no_redis(self, no_redis_client):
        response = no_redis_client.delete("/api/traces")
        assert response.status_code == 503
        assert response.json()["error"] == "Redis not available"

    def test_traces_returns_500_when_xrevrange_fails(self, fake_redis, client):
        fake_redis.xrevrange.side_effect = Exception("Redis connection lost")

        response = client.get("/api/traces")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to read traces"

    def test_traces_stats_returns_500_when_xrange_fails(self, fake_redis, client):
        fake_redis.xrange.side_effect = Exception("Redis timeout")

        response = client.get("/api/traces/stats?window=5m")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to read traces"

    def test_delete_traces_returns_500_when_delete_fails(self, fake_redis, client):
        fake_redis.delete.side_effect = Exception("Redis connection refused")

        response = client.delete("/api/traces")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to delete traces"

    def test_get_redis_skips_domain_on_exception(self, test_domain, fake_redis):
        from protean.server.observatory.api import _get_redis

        broken = Domain(name="Broken", config={})
        broken.init(traverse=False)
        fake_redis.xrevrange.return_value = [
            (b"1700000000000-0", {b"data": json.dumps(_make_trace()).encode()}),
        ]

        with patch.object(broken, "domain_context", side_effect=RuntimeError("broken")):
            assert _get_redis([broken, test_domain]) is fake_redis

            client = TestClient(Observatory(domains=[broken, test_domain]).app)
            response = client.get("/api/traces")

        assert response.status_code == 200
        assert response.json()["count"] == 1


class TestTracesEdgeCases:
    def test_traces_skips_entries_with_no_data_field(self, fake_redis, client):
        fake_redis.xrevrange.return_value = [
            (b"1234-0", {b"other": b"value"}),
        ]

        response = client.get("/api/traces")
        assert response.status_code == 200
        assert response.json()["count"] == 0

    def test_traces_handles_malformed_json(self, fake_redis, client):
        fake_redis.xrevrange.return_value = [
            (b"1234-0", {b"data": b"not-valid-json{{{"}),
        ]

        response = client.get("/api/traces")
        assert response.status_code == 200
        assert response.json()["count"] == 0

    @pytest.mark.parametrize(
        "fields",
        [{b"other": b"value"}, {b"data": b"{{invalid"}],
        ids=["no_data_field", "malformed_json"],
    )
    @pytest.mark.parametrize(
        "path",
        [
            "/api/traces",
            "/api/traces/stats?window=7d",
            "/api/traces/timeline?window=7d",
        ],
    )
    def test_skipped_entries_log_nothing(
        self, fake_redis, client, caplog, fields, path
    ):
        fake_redis.xrevrange.return_value = [(b"1700000000000-0", fields)]
        fake_redis.xrange.return_value = [(b"1700000000000-0", fields)]

        with caplog.at_level(logging.DEBUG, logger="protean"):
            response = client.get(path)

        assert response.status_code == 200
        assert caplog.records == []

    def test_traces_decodes_bytes_stream_id(self, fake_redis, client):
        trace_data = json.dumps(_make_trace())
        fake_redis.xrevrange.return_value = [
            (b"1700000000000-0", {b"data": trace_data.encode()}),
        ]

        response = client.get("/api/traces")
        data = response.json()
        assert data["count"] == 1
        assert data["traces"][0]["_stream_id"] == "1700000000000-0"

    def test_traces_decodes_string_stream_id(self):
        from protean.server.observatory.api import _decode_stream_id

        assert _decode_stream_id("1234-0") == "1234-0"
        assert _decode_stream_id(b"1234-0") == "1234-0"

    def test_traces_stats_skips_entries_with_no_data(self, fake_redis, client):
        fake_redis.xrange.return_value = [
            (b"1234-0", {b"other": b"value"}),
        ]

        response = client.get("/api/traces/stats?window=7d")
        data = response.json()
        assert data["total"] == 0

    def test_traces_stats_skips_malformed_json(self, fake_redis, client):
        fake_redis.xrange.return_value = [
            (b"1234-0", {b"data": b"{{invalid"}),
        ]

        response = client.get("/api/traces/stats?window=7d")
        data = response.json()
        assert data["total"] == 0

    def test_traces_stats_decodes_bytes_data(self, fake_redis, client):
        trace_data = json.dumps(
            _make_trace(event="handler.completed", duration_ms=25.0)
        )
        fake_redis.xrange.return_value = [
            (b"1234-0", {b"data": trace_data.encode("utf-8")}),
        ]

        response = client.get("/api/traces/stats?window=7d")
        data = response.json()
        assert data["total"] == 1
        assert data["avg_latency_ms"] == 25.0


def _seed_traces_at(redis_conn, entries: list[tuple[int, dict]]) -> None:
    for ts_ms, trace in entries:
        stream_id = f"{ts_ms}-0"
        redis_conn.xadd(TRACE_STREAM, {"data": json.dumps(trace)}, id=stream_id)


@pytest.mark.redis
class TestTracesTimelineEndpoint:
    def test_timeline_returns_dense_buckets_when_no_data(self, client, redis_conn):
        response = client.get("/api/traces/timeline?window=5m")
        assert response.status_code == 200
        data = response.json()
        assert data["window"] == "5m"
        assert data["bucket_ms"] == 10_000
        buckets = data["buckets"]
        # A 5m window in 10s buckets gives about 30 buckets.
        assert len(buckets) >= 28
        assert len(buckets) <= 32
        for b in buckets:
            assert b["total"] == 0
            assert b["success"] == 0
            assert b["errors"] == 0

    def test_timeline_buckets_are_time_ordered(self, client, redis_conn):
        response = client.get("/api/traces/timeline?window=5m")
        data = response.json()
        buckets = data["buckets"]
        times = [b["time_ms"] for b in buckets]
        assert times == sorted(times)

    def test_timeline_aggregates_traces_correctly(self, client, redis_conn):
        import time as _time

        now_ms = int(_time.time() * 1000)
        ts = now_ms - 5000

        entries = [
            (ts, _make_trace(event="handler.completed", message_id="msg-1")),
            (ts + 1, _make_trace(event="handler.completed", message_id="msg-2")),
            (ts + 2, _make_trace(event="handler.failed", message_id="msg-3")),
            (ts + 3, _make_trace(event="message.dlq", message_id="msg-4")),
            (ts + 4, _make_trace(event="message.handled", message_id="msg-5")),
            (ts + 5, _make_trace(event="handler.started", message_id="msg-6")),
        ]
        _seed_traces_at(redis_conn, entries)

        response = client.get("/api/traces/timeline?window=5m")
        data = response.json()
        buckets = data["buckets"]

        # A bucket edge can fall between the traces, so the test sums every bucket.
        total = sum(b["total"] for b in buckets)
        success = sum(b["success"] for b in buckets)
        errors = sum(b["errors"] for b in buckets)

        assert total == 6
        assert success == 3  # 2 handler.completed + 1 message.handled
        assert errors == 2  # 1 handler.failed + 1 message.dlq

    def test_timeline_neutral_events_count_total_only(self, client, redis_conn):
        import time as _time

        now_ms = int(_time.time() * 1000)
        ts = now_ms - 5000

        entries = [
            (ts, _make_trace(event="handler.started", message_id="msg-1")),
            (ts + 1, _make_trace(event="outbox.published", message_id="msg-2")),
        ]
        _seed_traces_at(redis_conn, entries)

        response = client.get("/api/traces/timeline?window=5m")
        data = response.json()
        buckets = data["buckets"]

        total = sum(b["total"] for b in buckets)
        success = sum(b["success"] for b in buckets)
        errors = sum(b["errors"] for b in buckets)

        assert total == 2
        assert success == 0
        assert errors == 0

    def test_timeline_rejects_invalid_window(self, client):
        response = client.get("/api/traces/timeline?window=10m")
        assert response.status_code == 400
        assert "Invalid window" in response.json()["error"]

    def test_timeline_supports_all_windows(self, client, redis_conn):
        expected_bucket_ms = {
            "5m": 10_000,
            "15m": 30_000,
            "1h": 120_000,
            "24h": 3_600_000,
            "7d": 21_600_000,
        }
        for window, bucket_ms in expected_bucket_ms.items():
            response = client.get(f"/api/traces/timeline?window={window}")
            assert response.status_code == 200
            data = response.json()
            assert data["window"] == window
            assert data["bucket_ms"] == bucket_ms

    def test_timeline_bucket_count_per_window(self, client, redis_conn):
        expected_ranges = {
            "5m": (28, 32),
            "15m": (28, 32),
            "1h": (28, 32),
            "24h": (22, 26),
            "7d": (26, 30),
        }
        for window, (lo, hi) in expected_ranges.items():
            response = client.get(f"/api/traces/timeline?window={window}")
            data = response.json()
            bucket_count = len(data["buckets"])
            assert lo <= bucket_count <= hi, (
                f"window={window}: expected {lo}-{hi} buckets, got {bucket_count}"
            )

    def test_timeline_covers_full_window_with_sparse_data(self, client, redis_conn):
        import time as _time

        now_ms = int(_time.time() * 1000)
        ts = now_ms - 4 * 60 * 1000

        _seed_traces_at(
            redis_conn,
            [
                (ts, _make_trace(event="handler.completed", message_id="msg-sparse")),
            ],
        )

        response = client.get("/api/traces/timeline?window=5m")
        data = response.json()
        buckets = data["buckets"]

        # A 5m window in 10s buckets gives about 30 buckets.
        assert len(buckets) >= 28

        non_zero = [b for b in buckets if b["total"] > 0]
        assert len(non_zero) == 1
        assert non_zero[0]["total"] == 1
        assert non_zero[0]["success"] == 1

    def test_timeline_default_window_is_5m(self, client, redis_conn):
        response = client.get("/api/traces/timeline")
        assert response.status_code == 200
        data = response.json()
        assert data["window"] == "5m"
        assert data["bucket_ms"] == 10_000


class TestTracesTimelineNoRedis:
    @pytest.mark.no_test_domain
    def test_timeline_returns_503_when_no_redis(self, no_redis_client):
        response = no_redis_client.get("/api/traces/timeline?window=5m")
        assert response.status_code == 503
        assert response.json()["error"] == "Redis not available"

    def test_timeline_returns_500_when_xrange_fails(self, fake_redis, client):
        fake_redis.xrange.side_effect = Exception("Redis connection lost")

        response = client.get("/api/traces/timeline?window=5m")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to read traces"


class TestTracesTimelineEdgeCases:
    def test_timeline_skips_entries_with_no_data_field(self, fake_redis, client):
        fake_redis.xrange.return_value = [
            (b"1700000000000-0", {b"other": b"value"}),
        ]

        response = client.get("/api/traces/timeline?window=7d")
        data = response.json()
        # The timeline skips the entry that has no data field.
        total = sum(b["total"] for b in data["buckets"])
        assert total == 0

    def test_timeline_skips_malformed_json(self, fake_redis, client):
        fake_redis.xrange.return_value = [
            (b"1700000000000-0", {b"data": b"{{invalid-json"}),
        ]

        response = client.get("/api/traces/timeline?window=7d")
        data = response.json()
        total = sum(b["total"] for b in data["buckets"])
        assert total == 0
