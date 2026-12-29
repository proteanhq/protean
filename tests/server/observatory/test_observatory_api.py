"""The tests marked ``redis`` read a running Redis server.

The other tests use a real domain. The core test lane has no Redis server. Where an endpoint reads Redis directly, the
tests replace the broker's raw redis-py client with an in-memory stand-in.
"""

import asyncio
import contextlib
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient

from protean import Aggregate, Domain, Event, EventHandler, Subscriber, handle
from protean.adapters.broker.redis import DATA_FIELD
from protean.server.observatory import (
    Observatory,
    _GracefulShutdownMiddleware,
    create_observatory_app,
)
from protean.server.observatory.api import (
    _INTERNAL_STREAMS,
    _broker_health,
    _broker_info,
    _discover_streams,
    _outbox_status,
    _parse_worker_key,
)
from protean.utils.dlq import collect_dlq_streams


@pytest.fixture
def observatory(test_domain):
    return Observatory(domains=[test_domain])


@pytest.fixture
def client(observatory):
    return TestClient(observatory.app)


@pytest.mark.redis
class TestDashboardEndpoint:
    def test_dashboard_returns_html(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]


@pytest.mark.redis
class TestHealthEndpoint:
    def test_health_endpoint_returns_ok(self, client):
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "domains" in data
        assert "infrastructure" in data

    def test_health_shows_broker_details(self, client):
        response = client.get("/api/health")
        data = response.json()
        broker_info = data["infrastructure"]["redis"]
        assert "healthy" in broker_info
        assert "version" in broker_info
        assert "connected_clients" in broker_info
        assert "memory" in broker_info
        assert "ops_per_sec" in broker_info

    def test_health_lists_domain_names(self, client, test_domain):
        response = client.get("/api/health")
        data = response.json()
        assert test_domain.name in data["domains"]


@pytest.mark.redis
class TestOutboxEndpoint:
    def test_outbox_returns_counts(self, client, test_domain):
        response = client.get("/api/outbox")
        assert response.status_code == 200
        data = response.json()
        assert test_domain.name in data

    def test_outbox_domain_has_status_field(self, client, test_domain):
        response = client.get("/api/outbox")
        data = response.json()
        domain_data = data[test_domain.name]
        assert "status" in domain_data


@pytest.mark.redis
class TestStreamsEndpoint:
    def test_streams_returns_message_counts(self, client):
        response = client.get("/api/streams")
        assert response.status_code == 200
        data = response.json()
        assert "message_counts" in data
        assert "streams" in data
        assert "consumer_groups" in data


@pytest.mark.redis
class TestStatsEndpoint:
    def test_stats_combines_outbox_and_stream_data(self, client, test_domain):
        response = client.get("/api/stats")
        assert response.status_code == 200
        data = response.json()
        assert "outbox" in data
        assert "message_counts" in data
        assert "streams" in data
        assert test_domain.name in data["outbox"]


def _domain_without_broker(name: str = "no-broker") -> Domain:
    """Return a domain that was never initialized, so it has no broker and no outbox."""
    return Domain(name=name)


def _domain_without_redis(name: str = "no-redis") -> Domain:
    domain = Domain(name=name)
    domain.config["brokers"] = {"default": {"provider": "inline"}}
    domain.init(traverse=False)
    return domain


class TestOutboxStatusErrorPaths:
    def test_returns_error_on_exception(self, test_domain):
        with patch.object(
            test_domain, "_get_outbox_repo", side_effect=RuntimeError("connection lost")
        ):
            result = _outbox_status(test_domain)

        assert result["status"] == "error"
        assert result["error"] == "Failed to query outbox"
        assert "connection lost" not in result["error"]


@pytest.mark.no_test_domain
class TestBrokerHealthErrorPaths:
    def test_returns_error_when_no_broker(self):
        result = _broker_health(_domain_without_broker())

        assert result["status"] == "error"
        assert result["error"] == "No default broker configured"

    def test_returns_error_on_exception(self):
        domain = _domain_without_redis()
        broker = domain.brokers["default"]

        with patch.object(
            broker, "health", side_effect=RuntimeError("connection refused")
        ):
            result = _broker_health(domain)

        assert result["status"] == "error"
        assert result["error"] == "Failed to query broker health"
        assert "connection refused" not in result["error"]


@pytest.mark.no_test_domain
class TestBrokerInfoErrorPaths:
    def test_returns_error_when_no_broker(self):
        result = _broker_info(_domain_without_broker())

        assert result["status"] == "error"
        assert result["error"] == "No default broker configured"

    def test_returns_error_on_exception(self):
        domain = _domain_without_redis()
        broker = domain.brokers["default"]

        with patch.object(
            broker, "_consumer_groups", side_effect=RuntimeError("timeout")
        ):
            result = _broker_info(domain)

        assert result["status"] == "error"
        assert result["error"] == "Failed to query broker info"
        assert "timeout" not in result["error"]


@pytest.mark.no_test_domain
class TestAPIEndpointsWithFailingDomain:
    @pytest.fixture
    def failing_client(self):
        observatory = Observatory(domains=[_domain_without_broker("failing-domain")])
        return TestClient(observatory.app)

    def test_health_endpoint_with_no_broker(self, failing_client):
        response = failing_client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "domains" in data

    def test_outbox_endpoint_with_failing_domain(self, failing_client):
        response = failing_client.get("/api/outbox")
        assert response.status_code == 200
        data = response.json()
        assert "failing-domain" in data
        assert data["failing-domain"]["status"] == "error"

    def test_streams_endpoint_with_no_broker(self, failing_client):
        response = failing_client.get("/api/streams")
        assert response.status_code == 200

    def test_stats_endpoint_with_failures(self, failing_client):
        response = failing_client.get("/api/stats")
        assert response.status_code == 200
        data = response.json()
        assert "outbox" in data
        assert data["outbox"]["failing-domain"]["status"] == "error"


class TestObservatoryFactory:
    def test_create_observatory_app_custom_title(self, test_domain):
        app = create_observatory_app(domains=[test_domain], title="Custom Title")
        assert isinstance(app, FastAPI)
        assert app.title == "Custom Title"


class TestObservatoryConfiguration:
    def test_cors_disabled(self, test_domain):
        observatory = Observatory(domains=[test_domain], enable_cors=False)

        client = TestClient(observatory.app)
        response = client.get("/api/health")
        assert response.status_code == 200

    def test_root_renders_overview_template(self, test_domain):
        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)
        response = client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        # ``base.html``, which the overview template extends, holds the Observatory title.
        assert "Observatory" in response.text


class TestGracefulShutdownMiddleware:
    def test_non_http_scope_passes_through(self):
        calls = []

        async def inner_app(scope, receive, send):
            calls.append(scope["type"])

        middleware = _GracefulShutdownMiddleware(inner_app)
        asyncio.run(middleware({"type": "websocket"}, None, None))
        assert calls == ["websocket"]

    def test_cancelled_error_absorbed_after_response_started(self):
        async def inner_app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            raise asyncio.CancelledError()

        sent_messages = []

        async def mock_send(message):
            sent_messages.append(message)

        middleware = _GracefulShutdownMiddleware(inner_app)
        asyncio.run(middleware({"type": "http"}, None, mock_send))
        assert sent_messages[0]["type"] == "http.response.start"
        assert sent_messages[1] == {
            "type": "http.response.body",
            "body": b"",
            "more_body": False,
        }

    def test_cancelled_error_absorbed_before_response_started(self):
        async def inner_app(scope, receive, send):
            raise asyncio.CancelledError()

        middleware = _GracefulShutdownMiddleware(inner_app)
        asyncio.run(middleware({"type": "http"}, None, None))

    def test_cancelled_error_with_broken_send(self, caplog):
        async def inner_app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            raise asyncio.CancelledError()

        async def broken_send(message):
            if message.get("type") == "http.response.body":
                raise ConnectionResetError("client gone")

        middleware = _GracefulShutdownMiddleware(inner_app)
        with caplog.at_level(logging.DEBUG, logger="protean.server.observatory"):
            asyncio.run(middleware({"type": "http"}, None, broken_send))

        assert (
            "Could not end the response on shutdown: "
            "ConnectionResetError('client gone')"
        ) in caplog.messages


class TestObservatoryRun:
    def test_run_calls_uvicorn(self, test_domain):
        observatory = Observatory(domains=[test_domain])

        with patch("protean.server.observatory.uvicorn") as mock_uvicorn:
            observatory.run(host="127.0.0.1", port=8888)
            mock_uvicorn.run.assert_called_once_with(
                observatory.app, host="127.0.0.1", port=8888
            )


class TestDiscoverStreams:
    def test_returns_empty_when_redis_is_none(self):
        assert _discover_streams(None) == []

    @pytest.mark.parametrize(
        "keys, expected",
        [
            pytest.param(
                [b"identity::customer", b"catalogue::product"],
                ["catalogue::product", "identity::customer"],
                id="application_streams",
            ),
            pytest.param([b"ordering::order"], ["ordering::order"], id="bytes_keys"),
            pytest.param(["ordering::order"], ["ordering::order"], id="string_keys"),
            pytest.param(
                [b"z-stream", b"a-stream", b"m-stream"],
                ["a-stream", "m-stream", "z-stream"],
                id="sorted",
            ),
        ],
    )
    def test_returns_the_scanned_keys_decoded_and_sorted(self, keys, expected):
        mock_redis = MagicMock()
        # One page only: a second SCAN call raises, so a loop that does not
        # stop at cursor 0 fails instead of hanging.
        mock_redis.scan.side_effect = [(0, keys)]

        result = _discover_streams(mock_redis)

        assert result == expected
        assert all(isinstance(name, str) for name in result)

    def test_excludes_internal_trace_stream(self):
        from protean.server.tracing import TRACE_STREAM

        mock_redis = MagicMock()
        mock_redis.scan.side_effect = [
            (0, [TRACE_STREAM.encode(), b"identity::customer"]),
        ]

        result = _discover_streams(mock_redis)

        assert result == ["identity::customer"]
        assert TRACE_STREAM in _INTERNAL_STREAMS

    def test_returns_empty_on_redis_error(self):
        mock_redis = MagicMock()
        mock_redis.scan.side_effect = Exception("connection lost")

        result = _discover_streams(mock_redis)

        assert result == []

    def test_paginates_through_cursor(self):
        mock_redis = MagicMock()
        # A SCAN cursor of 0 marks the last page.
        mock_redis.scan.side_effect = [
            (42, [b"identity::customer"]),
            (0, [b"catalogue::product"]),
        ]

        result = _discover_streams(mock_redis)

        assert result == ["catalogue::product", "identity::customer"]
        assert mock_redis.scan.call_count == 2


@pytest.mark.redis
class TestQueueDepthEndpoint:
    def test_queue_depth_returns_structure(self, client):
        response = client.get("/api/queue-depth")
        assert response.status_code == 200
        data = response.json()
        assert "timestamp" in data
        assert "outbox" in data
        assert "streams" in data
        assert "totals" in data

    def test_queue_depth_totals_have_expected_keys(self, client):
        response = client.get("/api/queue-depth")
        data = response.json()
        totals = data["totals"]
        assert "outbox_pending" in totals
        assert "stream_depth" in totals
        assert "consumer_pending" in totals


@pytest.mark.no_test_domain
class TestQueueDepthWithoutBroker:
    def test_queue_depth_returns_zeros_when_no_broker(self):
        domain = _domain_without_broker("no-broker-domain")

        observatory = Observatory(domains=[domain])
        client = TestClient(observatory.app)

        response = client.get("/api/queue-depth")
        assert response.status_code == 200
        data = response.json()
        assert data["totals"]["outbox_pending"] == 0
        assert data["totals"]["stream_depth"] == 0
        assert data["totals"]["consumer_pending"] == 0


class TestParseWorkerKey:
    @pytest.mark.parametrize(
        "consumer_name, hostname, pid",
        [
            pytest.param(
                "OrderProjector-worker01-12345-abcdef",
                "worker01",
                "12345",
                id="standard_consumer_name",
            ),
            pytest.param(
                "CustomerProjector-abc123def456-7890-ff00ee",
                "abc123def456",
                "7890",
                id="docker_container_id_as_hostname",
            ),
            pytest.param(
                "MyHandler-my-long-host-99-1234-aabbcc",
                "my-long-host-99",
                "1234",
                id="hostname_with_hyphens",
            ),
        ],
    )
    def test_parses_class_hostname_pid_hex(self, consumer_name, hostname, pid):
        assert _parse_worker_key(consumer_name) == (hostname, pid)

    @pytest.mark.parametrize(
        "consumer_name",
        [
            pytest.param("simplestring", id="no_hyphens"),
            # The second-to-last segment is not a PID.
            pytest.param("Handler-notanumber-abcdef", id="pid_not_numeric"),
            # Too few segments to parse.
            pytest.param("Handler-abcdef", id="two_segment_name"),
            # prefix="X", pid="1234", hex="abcdef": the prefix "X" has no
            # hyphen, so there is no class name to strip.
            pytest.param("X-1234-abcdef", id="class_name_without_hyphen_prefix"),
        ],
    )
    def test_falls_back_to_the_whole_name_and_pid_zero(self, consumer_name):
        assert _parse_worker_key(consumer_name) == (consumer_name, "0")


@pytest.mark.redis
class TestConsumersEndpoint:
    def test_consumers_returns_structure(self, client):
        response = client.get("/api/consumers")
        assert response.status_code == 200
        data = response.json()
        assert "consumers" in data
        assert "count" in data
        assert isinstance(data["consumers"], list)
        assert data["count"] == len(data["consumers"])

    def test_consumers_shows_real_consumers_after_xreadgroup(self, client, test_domain):
        broker = test_domain.brokers.get("default")
        redis_conn = broker.get_connection()
        stream = "observatory-test::consumer-check"
        group = "TestConsumerGroup"
        consumer_name = "TestHandler-testhost-1234-aabbcc"

        redis_conn.xadd(stream, {"data": "hello"})
        # The group may already exist from an earlier run.
        with contextlib.suppress(Exception):
            redis_conn.xgroup_create(stream, group, id="0", mkstream=True)
        redis_conn.xreadgroup(group, consumer_name, {stream: ">"}, count=1)

        response = client.get("/api/consumers")
        data = response.json()

        matching = [
            c
            for c in data["consumers"]
            if c["consumer_name"] == consumer_name and c["stream"] == stream
        ]
        assert len(matching) == 1
        entry = matching[0]
        assert entry["group"] == group
        assert entry["stream"] == stream
        assert "pending" in entry
        assert "idle_ms" in entry

    def test_consumers_returns_empty_when_no_streams(self, test_domain):
        # Use a fresh domain with a fresh Redis database
        broker = test_domain.brokers.get("default")
        broker.get_connection().flushdb()

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/consumers")
        data = response.json()
        assert isinstance(data["consumers"], list)
        assert data["count"] == 0


@pytest.mark.no_test_domain
class TestConsumersEndpointNoRedis:
    def test_consumers_returns_503_when_no_redis(self):
        observatory = Observatory(domains=[_domain_without_redis()])
        client = TestClient(observatory.app)

        response = client.get("/api/consumers")
        assert response.status_code == 503
        data = response.json()
        assert data["error"] == "Redis not available"
        assert data["consumers"] == []
        assert data["count"] == 0


@pytest.mark.redis
class TestWorkersEndpoint:
    def test_workers_returns_structure(self, client):
        response = client.get("/api/workers")
        assert response.status_code == 200
        data = response.json()
        assert "workers" in data
        assert "count" in data
        assert "timestamp" in data
        assert isinstance(data["workers"], list)

    def test_workers_groups_consumers_by_host_and_pid(self, client, test_domain):
        broker = test_domain.brokers.get("default")
        redis_conn = broker.get_connection()

        stream = "observatory-test::workers-grouping"
        group = "WorkerGroupTestHandler"

        # The consumer names carry two host and PID pairs, so they belong to two workers.
        consumer_w1 = "WorkerGroupTestHandler-host1-1000-aaa111"
        consumer_w2 = "WorkerGroupTestHandler-host2-2000-bbb222"

        redis_conn.xadd(stream, {"data": "msg1"})
        redis_conn.xadd(stream, {"data": "msg2"})
        with contextlib.suppress(Exception):
            redis_conn.xgroup_create(stream, group, id="0", mkstream=True)

        redis_conn.xreadgroup(group, consumer_w1, {stream: ">"}, count=1)
        redis_conn.xreadgroup(group, consumer_w2, {stream: ">"}, count=1)

        response = client.get("/api/workers")
        data = response.json()
        assert data["count"] >= 2

        workers_by_id = {w["worker_id"]: w for w in data["workers"]}
        assert "host1-1000" in workers_by_id
        assert "host2-2000" in workers_by_id

        w1 = workers_by_id["host1-1000"]
        assert w1["hostname"] == "host1"
        assert w1["pid"] == 1000
        assert w1["subscription_count"] >= 1

    def test_workers_throughput_structure(self, client, test_domain):
        broker = test_domain.brokers.get("default")
        redis_conn = broker.get_connection()

        stream = "observatory-test::workers-throughput"
        group = "ThroughputHandler"
        consumer = "ThroughputHandler-sparkhost-999-ccddee"

        redis_conn.xadd(stream, {"data": "msg"})
        with contextlib.suppress(Exception):
            redis_conn.xgroup_create(stream, group, id="0", mkstream=True)
        redis_conn.xreadgroup(group, consumer, {stream: ">"}, count=1)

        response = client.get("/api/workers")
        data = response.json()

        worker = None
        for w in data["workers"]:
            if w["worker_id"] == "sparkhost-999":
                worker = w
                break
        assert worker is not None

        tp = worker["throughput"]
        assert tp["window_seconds"] == 300
        assert tp["bucket_seconds"] == 10
        assert isinstance(tp["counts"], list)
        assert len(tp["counts"]) == 30
        assert "total" in tp

    def test_workers_active_when_recently_read(self, client, test_domain):
        broker = test_domain.brokers.get("default")
        redis_conn = broker.get_connection()

        stream = "observatory-test::workers-active"
        group = "ActiveHandler"
        consumer = "ActiveHandler-activehost-111-ffffff"

        redis_conn.xadd(stream, {"data": "msg"})
        with contextlib.suppress(Exception):
            redis_conn.xgroup_create(stream, group, id="0", mkstream=True)
        # The read sets the consumer's idle time to near zero.
        redis_conn.xreadgroup(group, consumer, {stream: ">"}, count=1)

        response = client.get("/api/workers")
        data = response.json()

        worker = None
        for w in data["workers"]:
            if w["worker_id"] == "activehost-111":
                worker = w
                break
        assert worker is not None
        assert worker["status"] == "active"

    def test_workers_includes_subscriptions_list(self, client, test_domain):
        broker = test_domain.brokers.get("default")
        redis_conn = broker.get_connection()

        stream1 = "observatory-test::workers-subs-a"
        stream2 = "observatory-test::workers-subs-b"
        group1 = "SubsHandlerA"
        group2 = "SubsHandlerB"
        # Both consumers share one host and PID, under different handlers.
        consumer1 = "SubsHandlerA-subshost-555-aaa"
        consumer2 = "SubsHandlerB-subshost-555-bbb"

        for stream, group, consumer in [
            (stream1, group1, consumer1),
            (stream2, group2, consumer2),
        ]:
            redis_conn.xadd(stream, {"data": "msg"})
            with contextlib.suppress(Exception):
                redis_conn.xgroup_create(stream, group, id="0", mkstream=True)
            redis_conn.xreadgroup(group, consumer, {stream: ">"}, count=1)

        response = client.get("/api/workers")
        data = response.json()

        worker = None
        for w in data["workers"]:
            if w["worker_id"] == "subshost-555":
                worker = w
                break
        assert worker is not None
        assert worker["subscription_count"] == 2
        assert len(worker["subscriptions"]) == 2


@pytest.mark.no_test_domain
class TestWorkersEndpointNoRedis:
    def test_workers_returns_503_when_no_redis(self):
        observatory = Observatory(domains=[_domain_without_redis()])
        client = TestClient(observatory.app)

        response = client.get("/api/workers")
        assert response.status_code == 503
        data = response.json()
        assert data["error"] == "Redis not available"
        assert data["workers"] == []
        assert data["count"] == 0


def _stand_in_redis(domain: Domain) -> MagicMock:
    """Give the domain's Redis broker a stand-in redis-py client, and return the stand-in.

    The core test lane has no Redis server. Each test sets the stand-in's replies,
    including the bytes keys and non-dict entries that redis-py can return.
    """
    redis_conn = MagicMock(spec=redis.Redis)
    domain.brokers["default"]._adapter.redis_instance = redis_conn
    return redis_conn


class TestWorkersStatusThresholds:
    """The stand-in Redis client sets each consumer's idle time exactly.

    A real Redis server reports idle time from its own clock, so a test cannot hold it
    at a chosen value.
    """

    def _make_client_with_idle(self, domain: Domain, idle_ms: int) -> TestClient:
        redis_conn = _stand_in_redis(domain)
        redis_conn.scan.return_value = (0, [b"test::stream"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "Handler", "pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            {"name": "Handler-host1-1000-abc", "pending": 0, "idle": idle_ms}
        ]
        redis_conn.xrange.return_value = []

        observatory = Observatory(domains=[domain])
        return TestClient(observatory.app)

    @pytest.mark.parametrize(
        "idle_ms, status",
        [
            pytest.param(1000, "active", id="active_below_5_minutes"),
            pytest.param(600_000, "idle", id="idle_between_5_and_30_minutes"),
            pytest.param(3_600_000, "offline", id="offline_above_30_minutes"),
        ],
    )
    def test_status_follows_idle_time(self, test_domain, idle_ms, status):
        """A worker with no trace throughput gets its status from its idle time."""
        client = self._make_client_with_idle(test_domain, idle_ms)
        data = client.get("/api/workers").json()
        assert data["workers"][0]["status"] == status

    def test_status_active_with_trace_throughput_overrides_idle(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"test::stream"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "Handler", "pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            {"name": "Handler-host1-1000-abc123", "pending": 0, "idle": 3_600_000}
        ]

        import time

        now_ms = int(time.time() * 1000)
        trace_data = json.dumps(
            {"event": "handler.completed", "worker_id": "Handler-host1-1000-abc123"}
        )
        redis_conn.xrange.return_value = [
            (f"{now_ms - 1000}-0".encode(), {b"data": trace_data.encode()}),
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        data = client.get("/api/workers").json()
        worker = data["workers"][0]
        assert worker["status"] == "active"
        assert worker["throughput"]["total"] == 1


@pytest.mark.no_test_domain
class TestBrokerInfoSuccessPath:
    def test_returns_ok_with_broker_info(self):
        domain = _domain_without_redis("test-domain")
        # A stream name without "::", because the inline broker splits its group
        # keys on the first ":".
        domain.brokers["default"]._create_group("orders", "OrderHandler")

        result = _broker_info(domain)

        assert result["status"] == "ok"
        group = result["consumer_groups"]["OrderHandler"]
        assert group["name"] == "OrderHandler"
        assert group["consumer_count"] == 0
        assert group["pending"] == 0


class TestStreamsEndpointWithMockRedis:
    """/api/streams sums stream lengths and pending counts, and lists each consumer group."""

    def test_streams_aggregates_xlen_and_consumer_groups(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (
            0,
            [b"orders::order", b"inventory::product"],
        )
        # The endpoint reads the streams in sorted order, so ``inventory`` has 50 messages
        # and ``orders`` has 100.
        redis_conn.xlen.side_effect = [50, 100]
        redis_conn.xinfo_groups.side_effect = [
            [{"name": "ProductHandler", "pending": 3, "lag": 7}],
            [{"name": "OrderHandler", "pending": 5, "lag": 10}],
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/streams")
        assert response.status_code == 200
        data = response.json()

        assert data["message_counts"]["total_messages"] == 150
        assert data["message_counts"]["in_flight"] == 8
        assert data["streams"]["count"] == 2
        assert "OrderHandler" in data["consumer_groups"]
        assert data["consumer_groups"]["OrderHandler"]["pending"] == 5
        assert data["consumer_groups"]["OrderHandler"]["lag"] == 10

    def test_streams_handles_bytes_keys_in_consumer_groups(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.return_value = 42
        redis_conn.xinfo_groups.return_value = [
            {b"name": b"OrderHandler", b"pending": 3, b"lag": 5}
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/streams")
        data = response.json()

        assert data["message_counts"]["total_messages"] == 42
        assert data["message_counts"]["in_flight"] == 3
        assert "OrderHandler" in data["consumer_groups"]
        assert data["consumer_groups"]["OrderHandler"]["pending"] == 3
        assert data["consumer_groups"]["OrderHandler"]["lag"] == 5

    def test_streams_handles_mixed_string_and_bytes_keys(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.return_value = 10
        redis_conn.xinfo_groups.return_value = [
            {"name": "MixedHandler", b"pending": 7, "lag": 2}
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/streams")
        data = response.json()

        assert data["message_counts"]["in_flight"] == 7
        assert "MixedHandler" in data["consumer_groups"]

    def test_streams_skips_non_dict_group_entries(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.return_value = 10
        redis_conn.xinfo_groups.return_value = [
            "not-a-dict",
            {"name": "RealHandler", "pending": 1, "lag": 0},
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/streams")
        data = response.json()

        assert data["message_counts"]["in_flight"] == 1
        assert "RealHandler" in data["consumer_groups"]

    def test_streams_handles_xlen_exception(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.side_effect = Exception("Redis error")

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/streams")
        assert response.status_code == 200
        data = response.json()
        assert data["message_counts"]["total_messages"] == 0


class TestConsumersEndpointBytesHandling:
    def test_consumers_decodes_bytes_group_and_consumer_names(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {b"name": b"OrderHandler", "pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            {
                b"name": b"OrderHandler-host1-1000-abc123",
                b"pending": 2,
                b"idle": 5000,
            }
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/consumers")
        assert response.status_code == 200
        data = response.json()

        assert data["count"] == 1
        entry = data["consumers"][0]
        assert entry["consumer_name"] == "OrderHandler-host1-1000-abc123"
        assert entry["group"] == "OrderHandler"
        assert entry["stream"] == "orders::order"
        assert entry["pending"] == 2
        assert entry["idle_ms"] == 5000

    def test_consumers_handles_mixed_bytes_and_string_keys(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "OrderHandler", b"pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            {
                "name": "OrderHandler-host1-1000-abc123",
                b"pending": 1,
                "idle": 3000,
            }
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/consumers")
        data = response.json()

        assert data["count"] == 1
        entry = data["consumers"][0]
        assert entry["pending"] == 1
        assert entry["idle_ms"] == 3000

    def test_consumers_skips_non_dict_consumer_entries(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "OrderHandler", "pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            "not-a-dict",
            {"name": "OrderHandler-host1-1000-abc123", "pending": 0, "idle": 0},
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/consumers")
        data = response.json()
        assert data["count"] == 1

    def test_consumers_skips_group_with_no_name(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"pending": 0, "lag": 0},
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/consumers")
        data = response.json()
        assert data["count"] == 0


class TestQueueDepthStreamAggregation:
    """/api/queue-depth sums pending counts and adds each stream's largest lag."""

    def test_queue_depth_aggregates_lag_and_pending(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        # ``_discover_streams`` sorts the keys, so ``inventory::product`` has 100 messages
        # and ``orders::order`` has 200.
        redis_conn.scan.return_value = (
            0,
            [b"orders::order", b"inventory::product"],
        )
        redis_conn.xlen.side_effect = [100, 200]
        redis_conn.xinfo_groups.side_effect = [
            [
                {"name": "ProductHandler", "pending": 2, "lag": 8},
            ],
            [
                {"name": "OrderHandler", "pending": 5, "lag": 20},
                {"name": "OrderProjector", "pending": 3, "lag": 15},
            ],
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/queue-depth")
        assert response.status_code == 200
        data = response.json()

        # For each stream, the endpoint takes the largest group lag and then adds them: 8
        # for inventory and 20 for orders.
        assert data["totals"]["stream_depth"] == 28
        assert data["totals"]["consumer_pending"] == 10

        assert "orders::order" in data["streams"]
        assert data["streams"]["orders::order"]["length"] == 200
        assert "OrderHandler" in data["streams"]["orders::order"]["consumer_groups"]
        assert (
            data["streams"]["orders::order"]["consumer_groups"]["OrderHandler"][
                "pending"
            ]
            == 5
        )

    def test_queue_depth_handles_bytes_keys_in_groups(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.return_value = 50
        redis_conn.xinfo_groups.return_value = [
            {b"name": b"OrderHandler", b"pending": 4, b"lag": 12}
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/queue-depth")
        data = response.json()

        assert data["totals"]["stream_depth"] == 12
        assert data["totals"]["consumer_pending"] == 4

    def test_queue_depth_handles_xlen_exception(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.side_effect = Exception("Redis error")

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/queue-depth")
        assert response.status_code == 200
        data = response.json()

        assert data["totals"]["stream_depth"] == 0
        assert data["totals"]["consumer_pending"] == 0


class TestStatsEndpointStreamAggregation:
    """/api/stats sums stream lengths and pending counts across Redis streams."""

    def test_stats_aggregates_xlen_and_pending(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (
            0,
            [b"orders::order", b"inventory::product"],
        )
        redis_conn.xlen.side_effect = [100, 75]
        redis_conn.xinfo_groups.side_effect = [
            [{"name": "OrderHandler", "pending": 4, "lag": 0}],
            [
                {"name": "ProductHandler", "pending": 2, "lag": 0},
                {"name": "ProductProjector", "pending": 1, "lag": 0},
            ],
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/stats")
        assert response.status_code == 200
        data = response.json()

        assert data["message_counts"]["total_messages"] == 175
        assert data["message_counts"]["in_flight"] == 7
        assert data["streams"]["count"] == 2

    def test_stats_handles_bytes_keys_in_groups(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.return_value = 30
        redis_conn.xinfo_groups.return_value = [
            {b"name": b"OrderHandler", b"pending": 6, "lag": 0}
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/stats")
        data = response.json()

        assert data["message_counts"]["total_messages"] == 30
        assert data["message_counts"]["in_flight"] == 6

    def test_stats_handles_xlen_exception(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xlen.side_effect = Exception("Redis error")

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/stats")
        assert response.status_code == 200
        data = response.json()

        assert data["message_counts"]["total_messages"] == 0
        assert data["message_counts"]["in_flight"] == 0


class TestPartialReadFailures:
    """A failed read of one stream or group leaves the later ones in the response."""

    def _two_streams(self, domain: Domain) -> MagicMock:
        redis_conn = _stand_in_redis(domain)
        redis_conn.scan.return_value = (0, [b"orders::order", b"payments::payment"])
        return redis_conn

    def test_streams_keeps_the_streams_after_one_whose_length_fails(self, test_domain):
        redis_conn = self._two_streams(test_domain)
        redis_conn.xlen.side_effect = [redis.ResponseError("WRONGTYPE"), 7]
        redis_conn.xinfo_groups.return_value = [
            {"name": "PaymentHandler", "pending": 3, "lag": 1}
        ]

        client = TestClient(Observatory(domains=[test_domain]).app)
        data = client.get("/api/streams").json()

        assert data["message_counts"]["total_messages"] == 7
        assert data["message_counts"]["in_flight"] == 3
        assert data["streams"] == {
            "count": 2,
            "names": ["orders::order", "payments::payment"],
        }
        assert data["consumer_groups"] == {
            "PaymentHandler": {"stream": "payments::payment", "pending": 3, "lag": 1}
        }
        assert [c.args for c in redis_conn.xlen.call_args_list] == [
            ("orders::order",),
            ("payments::payment",),
        ]
        redis_conn.xinfo_groups.assert_called_once_with("payments::payment")

    def test_queue_depth_keeps_the_streams_after_one_whose_length_fails(
        self, test_domain
    ):
        redis_conn = self._two_streams(test_domain)
        redis_conn.xlen.side_effect = [redis.ResponseError("WRONGTYPE"), 7]
        redis_conn.xinfo_groups.return_value = [
            {"name": "PaymentHandler", "pending": 3, "lag": 4}
        ]

        client = TestClient(Observatory(domains=[test_domain]).app)
        data = client.get("/api/queue-depth").json()

        assert data["streams"] == {
            "payments::payment": {
                "length": 7,
                "consumer_groups": {"PaymentHandler": {"pending": 3, "lag": 4}},
            }
        }
        assert data["totals"]["stream_depth"] == 4
        assert data["totals"]["consumer_pending"] == 3

    def test_consumers_keeps_the_groups_after_one_whose_consumers_fail(
        self, test_domain
    ):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "OrderHandler", "pending": 0, "lag": 0},
            {"name": "OrderProjector", "pending": 0, "lag": 0},
        ]
        redis_conn.xinfo_consumers.side_effect = [
            redis.ResponseError("NOGROUP"),
            [{"name": "OrderProjector-host1-1000-abc", "pending": 1, "idle": 10}],
        ]

        client = TestClient(Observatory(domains=[test_domain]).app)
        data = client.get("/api/consumers").json()

        assert [(c["group"], c["consumer_name"]) for c in data["consumers"]] == [
            ("OrderProjector", "OrderProjector-host1-1000-abc")
        ]
        redis_conn.xinfo_groups.assert_called_once_with("orders::order")

    def test_consumers_skip_a_nameless_group_and_keep_the_next(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "", "pending": 0, "lag": 0},
            {"name": "OrderHandler", "pending": 0, "lag": 0},
        ]
        redis_conn.xinfo_consumers.return_value = [
            {"name": "OrderHandler-host1-1000-abc", "pending": 0, "idle": 10}
        ]

        client = TestClient(Observatory(domains=[test_domain]).app)
        data = client.get("/api/consumers").json()

        assert [c["group"] for c in data["consumers"]] == ["OrderHandler"]
        redis_conn.xinfo_consumers.assert_called_once_with(
            "orders::order", "OrderHandler"
        )


class TestHandlerReads:
    """Each handler reads the stream range its body covers, and stamps the read time."""

    def test_traces_with_a_filter_reads_three_times_the_count(self, test_domain):
        from protean.server.tracing import TRACE_STREAM

        redis_conn = _stand_in_redis(test_domain)
        redis_conn.xrevrange.return_value = []

        client = TestClient(Observatory(domains=[test_domain]).app)
        client.get("/api/traces?count=10&domain=identity")

        redis_conn.xrevrange.assert_called_once_with(TRACE_STREAM, count=30)

    def test_traces_for_a_message_id_reads_up_to_the_cap(self, test_domain):
        from protean.server.tracing import TRACE_STREAM

        redis_conn = _stand_in_redis(test_domain)
        redis_conn.xrevrange.return_value = []

        client = TestClient(Observatory(domains=[test_domain]).app)
        client.get("/api/traces?count=10&message_id=m1")

        redis_conn.xrevrange.assert_called_once_with(TRACE_STREAM, count=5000)

    def test_overview_reads_from_the_start_of_the_window(self, test_domain):
        from protean.server.tracing import TRACE_STREAM

        redis_conn = _stand_in_redis(test_domain)
        redis_conn.xrange.return_value = []

        client = TestClient(Observatory(domains=[test_domain]).app)
        before_ms = int(time.time() * 1000)
        client.get("/api/traces/overview?window=5m")
        after_ms = int(time.time() * 1000)

        redis_conn.xrange.assert_called_once()
        args, kwargs = redis_conn.xrange.call_args
        assert args == (TRACE_STREAM,)
        assert before_ms - 300_000 <= int(kwargs["min"]) <= after_ms - 300_000

    def test_workers_read_the_traces_of_the_throughput_window(self, test_domain):
        from protean.server.tracing import TRACE_STREAM

        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [])
        redis_conn.xrange.return_value = []

        client = TestClient(Observatory(domains=[test_domain]).app)
        before_ms = int(time.time() * 1000)
        client.get("/api/workers")
        after_ms = int(time.time() * 1000)

        redis_conn.xrange.assert_called_once()
        args, kwargs = redis_conn.xrange.call_args
        assert args == (TRACE_STREAM,)
        assert before_ms - 300_000 <= int(kwargs["min"]) <= after_ms - 300_000

    def test_queue_depth_timestamp_is_the_read_time_in_ms(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [])

        client = TestClient(Observatory(domains=[test_domain]).app)
        before_ms = time.time() * 1000
        data = client.get("/api/queue-depth").json()
        after_ms = time.time() * 1000

        assert before_ms <= data["timestamp"] <= after_ms


class _StreamRedis(redis.Redis):
    """In-memory stand-in for the redis-py client, holding streams only.

    The core test lane has no Redis server. The Redis broker's own DLQ methods
    run unchanged on top of this client, so the tests check the broker and the
    endpoint together. Entry IDs count up from ``1-0`` across all streams, and
    keys and values come back as bytes, as redis-py returns them.
    """

    def __init__(self) -> None:
        self.streams: dict[str, list[tuple[bytes, dict[bytes, bytes]]]] = {}
        self._next_id = 0

    @staticmethod
    def _id_key(stream_id: bytes | str) -> tuple[int, int]:
        text = stream_id.decode() if isinstance(stream_id, bytes) else stream_id
        ms, seq = text.split("-")
        return int(ms), int(seq)

    def xadd(self, name: str, fields: dict[str, str]) -> bytes:
        self._next_id += 1
        entry_id = f"{self._next_id}-0".encode()
        encoded = {k.encode(): v.encode() for k, v in fields.items()}
        self.streams.setdefault(name, []).append((entry_id, encoded))
        return entry_id

    def xrange(
        self, name: str, min: str = "-", max: str = "+", count: int | None = None
    ) -> list[tuple[bytes, dict[bytes, bytes]]]:
        entries = list(self.streams.get(name, []))
        if min != "-":
            entries = [e for e in entries if self._id_key(e[0]) >= self._id_key(min)]
        if max != "+":
            entries = [e for e in entries if self._id_key(e[0]) <= self._id_key(max)]
        return entries[:count] if count is not None else entries

    def xdel(self, name: str, *ids: str) -> int:
        before = len(self.streams.get(name, []))
        wanted = {self._id_key(i) for i in ids}
        self.streams[name] = [
            e for e in self.streams.get(name, []) if self._id_key(e[0]) not in wanted
        ]
        return before - len(self.streams[name])

    def xlen(self, name: str) -> int:
        return len(self.streams.get(name, []))

    def delete(self, *names: str) -> int:
        return sum(1 for n in names if self.streams.pop(n, None) is not None)


class _EntryTakenRedis(_StreamRedis):
    """Another worker removes each entry right after this client first reads it."""

    def xrange(
        self, name: str, min: str = "-", max: str = "+", count: int | None = None
    ) -> list[tuple[bytes, dict[bytes, bytes]]]:
        entries = super().xrange(name, min, max, count)
        self.xdel(name, *(e[0].decode() for e in entries))
        return entries


class _DLQOrder(Aggregate):
    name: str | None = None


class _DLQOrderPlaced(Event, part_of=_DLQOrder):
    name: str | None = None


class _OrderDLQHandler(
    EventHandler,
    part_of=_DLQOrder,
    stream_category="orders::order",
):
    @handle(_DLQOrderPlaced)
    def on_placed(self, event: _DLQOrderPlaced) -> None:
        pass


class _ProductDLQHandler(
    EventHandler,
    part_of=_DLQOrder,
    stream_category="inventory::product",
):
    @handle(_DLQOrderPlaced)
    def on_placed(self, event: _DLQOrderPlaced) -> None:
        pass


def _dlq_setup(
    domain: Domain, *, backfill: bool = False, redis_cls: type = _StreamRedis
) -> _StreamRedis:
    """Subscribe handlers to ``orders::order`` and ``inventory::product``.

    Gives the domain's Redis broker an in-memory client and returns it. With
    ``backfill``, priority lanes are on, so each subscription also has a
    backfill DLQ stream.
    """
    domain.register(_DLQOrder)
    domain.register(_DLQOrderPlaced)
    domain.register(_OrderDLQHandler)
    domain.register(_ProductDLQHandler)
    domain.init(traverse=False)
    if backfill:
        domain.config["server"]["priority_lanes"] = {"enabled": True}

    redis_conn = redis_cls()
    domain.brokers["default"]._adapter.redis_instance = redis_conn
    return redis_conn


def _add_dlq_message(
    redis_conn: _StreamRedis,
    dlq_stream: str = "orders::order:dlq",
    *,
    original_id: str = "orig-1",
    stream: str = "orders::order",
    consumer_group: str = "OrderHandler",
    failure_reason: str = "ValueError: bad data",
    failed_at: str = "2026-03-04T10:00:00Z",
    retry_count: int = 3,
) -> str:
    """Write a failed message to a DLQ stream the way the engine does. Returns its ID."""
    message: dict[str, Any] = {
        "type": "OrderPlaced",
        "data": {"order_id": "123"},
        "_dlq_metadata": {
            "original_id": original_id,
            "original_stream": stream,
            "consumer_group": consumer_group,
            "failure_reason": failure_reason,
            "failed_at": failed_at,
            "retry_count": retry_count,
        },
    }
    return redis_conn.xadd(dlq_stream, {DATA_FIELD: json.dumps(message)}).decode()


def _domain_without_dlq() -> Domain:
    """Return a domain whose default broker, Redis Pub/Sub, has no DLQ capability.

    The broker never connects, because these tests stop at the capability check.
    """
    domain = Domain(name="no-dlq")
    domain.config["brokers"] = {
        "default": {"provider": "redis_pubsub", "URI": "redis://127.0.0.1:1/0"}
    }
    domain.init(traverse=False)
    return domain


def _dlq_client(domain: Domain) -> TestClient:
    return TestClient(Observatory(domains=[domain]).app)


_WITHOUT_DLQ = pytest.mark.parametrize(
    "make_domain",
    [
        pytest.param(
            _domain_without_broker, id="no_broker", marks=pytest.mark.no_test_domain
        ),
        pytest.param(
            _domain_without_dlq, id="no_capability", marks=pytest.mark.no_test_domain
        ),
    ],
)


def _failing_capability_check(domain: Domain):
    """Make the broker's DLQ capability check raise an unexpected error."""
    return patch.object(
        type(domain.brokers["default"]),
        "capabilities",
        new_callable=PropertyMock,
        side_effect=RuntimeError("unexpected"),
    )


class TestDLQListEndpoint:
    def test_dlq_list_returns_entries(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        _add_dlq_message(redis_conn, original_id="orig-1")
        _add_dlq_message(redis_conn, original_id="orig-2")

        response = _dlq_client(test_domain).get("/api/dlq")
        assert response.status_code == 200
        data = response.json()

        assert data["total_count"] == 2
        assert data["entries"][0]["dlq_id"] == "1-0"
        assert data["entries"][1]["dlq_id"] == "2-0"
        assert data["entries"][0] == {
            "dlq_id": "1-0",
            "original_id": "orig-1",
            "stream": "orders::order",
            "consumer_group": "OrderHandler",
            "failure_reason": "ValueError: bad data",
            "failed_at": "2026-03-04T10:00:00Z",
            "retry_count": 3,
            "dlq_stream": "orders::order:dlq",
        }

    def test_dlq_list_with_subscription_filter(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        _add_dlq_message(redis_conn)
        _add_dlq_message(
            redis_conn, "inventory::product:dlq", stream="inventory::product"
        )

        response = _dlq_client(test_domain).get("/api/dlq?subscription=orders::order")
        assert response.status_code == 200
        data = response.json()
        assert data["total_count"] == 1
        assert data["entries"][0]["dlq_stream"] == "orders::order:dlq"

    def test_dlq_list_with_subscription_filter_includes_backfill(self, test_domain):
        redis_conn = _dlq_setup(test_domain, backfill=True)
        _add_dlq_message(redis_conn, "orders::order:dlq")
        _add_dlq_message(redis_conn, "orders::order:backfill:dlq")

        response = _dlq_client(test_domain).get("/api/dlq?subscription=orders::order")
        assert response.status_code == 200

        dlq_streams = {e["dlq_stream"] for e in response.json()["entries"]}
        assert "orders::order:dlq" in dlq_streams
        assert "orders::order:backfill:dlq" in dlq_streams

    def test_dlq_list_subscription_not_found(self, test_domain):
        _dlq_setup(test_domain)

        response = _dlq_client(test_domain).get(
            "/api/dlq?subscription=nonexistent::stream"
        )
        assert response.status_code == 404
        assert "No subscription" in response.json()["error"]

    @pytest.mark.no_test_domain
    def test_dlq_list_no_broker(self):
        response = _dlq_client(_domain_without_broker()).get("/api/dlq")
        assert response.status_code == 503
        assert response.json()["error"] == "No default broker configured"

    @pytest.mark.no_test_domain
    def test_dlq_list_broker_no_capability(self):
        response = _dlq_client(_domain_without_dlq()).get("/api/dlq")
        assert response.status_code == 501
        assert response.json()["error"] == "Broker does not support DLQ"

    def test_dlq_list_handles_exception(self, test_domain):
        with _failing_capability_check(test_domain):
            response = _dlq_client(test_domain).get("/api/dlq")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to list DLQ messages"


class TestDLQInspectEndpoint:
    def test_dlq_get_returns_entry_with_payload(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        dlq_id = _add_dlq_message(redis_conn)

        response = _dlq_client(test_domain).get(f"/api/dlq/{dlq_id}")
        assert response.status_code == 200
        data = response.json()

        assert data["dlq_id"] == "1-0"
        assert data["original_id"] == "orig-1"
        assert data["stream"] == "orders::order"
        assert data["consumer_group"] == "OrderHandler"
        assert data["failure_reason"] == "ValueError: bad data"
        assert data["failed_at"] == "2026-03-04T10:00:00Z"
        assert data["retry_count"] == 3
        assert data["dlq_stream"] == "orders::order:dlq"
        assert "_dlq_metadata" not in data["payload"]
        assert data["payload"] == {"type": "OrderPlaced", "data": {"order_id": "123"}}

    def test_dlq_get_not_found(self, test_domain):
        _dlq_setup(test_domain)

        response = _dlq_client(test_domain).get("/api/dlq/nonexistent-id")
        assert response.status_code == 404
        assert "not found" in response.json()["error"]

    def test_dlq_get_searches_multiple_streams(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        # ``orders::order:dlq`` holds an entry with a different ID.
        _add_dlq_message(redis_conn, "orders::order:dlq")
        dlq_id = _add_dlq_message(
            redis_conn, "inventory::product:dlq", stream="inventory::product"
        )
        assert collect_dlq_streams(test_domain) == [
            "orders::order:dlq",
            "inventory::product:dlq",
        ]

        response = _dlq_client(test_domain).get(f"/api/dlq/{dlq_id}")
        assert response.status_code == 200
        assert response.json()["dlq_id"] == "2-0"
        assert response.json()["dlq_stream"] == "inventory::product:dlq"

    @_WITHOUT_DLQ
    def test_dlq_get_unavailable(self, make_domain):
        response = _dlq_client(make_domain()).get("/api/dlq/some-id")
        assert response.status_code == 503
        assert response.json()["error"] == "DLQ not available"

    def test_dlq_get_handles_exception(self, test_domain):
        with _failing_capability_check(test_domain):
            response = _dlq_client(test_domain).get("/api/dlq/some-id")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to inspect DLQ message"


class _DLQAggregate(Aggregate):
    name: str | None = None


class _DLQEvent(Event, part_of=_DLQAggregate):
    name: str | None = None


class _DLQEventHandler(EventHandler, part_of=_DLQAggregate):
    @handle(_DLQEvent)
    def on_event(self, event: _DLQEvent) -> None:
        pass


@pytest.mark.redis
class TestDLQInspectEndpointWithRedis:
    def test_a_dlq_key_that_is_not_a_stream_returns_500(self, test_domain):
        test_domain.register(_DLQAggregate)
        test_domain.register(_DLQEvent)
        test_domain.register(_DLQEventHandler)
        test_domain.init(traverse=False)

        dlq_streams = collect_dlq_streams(test_domain)
        assert dlq_streams

        redis_client = test_domain.brokers["default"].get_connection()
        try:
            for dlq_stream in dlq_streams:
                redis_client.set(dlq_stream, "not-a-stream")

            client = TestClient(Observatory(domains=[test_domain]).app)
            response = client.get("/api/dlq/1-0")

            assert response.status_code == 500
            assert response.json() == {"error": "Failed to inspect DLQ message"}
        finally:
            redis_client.delete(*dlq_streams)


class TestDLQReplayEndpoint:
    def test_dlq_replay_success(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        dlq_id = _add_dlq_message(redis_conn, stream="orders::order")

        response = _dlq_client(test_domain).post(f"/api/dlq/{dlq_id}/replay")
        assert response.status_code == 200
        data = response.json()

        assert data["status"] == "ok"
        assert data["replayed"] is True
        assert data["target_stream"] == "orders::order"
        assert redis_conn.xlen("orders::order:dlq") == 0
        assert redis_conn.xlen("orders::order") == 1

    def test_dlq_replay_failure(self, test_domain):
        """Another worker takes the entry between the read and the replay, so the replay fails."""
        redis_conn = _dlq_setup(test_domain, redis_cls=_EntryTakenRedis)
        dlq_id = _add_dlq_message(redis_conn)

        response = _dlq_client(test_domain).post(f"/api/dlq/{dlq_id}/replay")
        assert response.status_code == 500
        assert response.json()["error"] == "Replay failed"

    def test_dlq_replay_not_found(self, test_domain):
        _dlq_setup(test_domain)

        response = _dlq_client(test_domain).post("/api/dlq/nonexistent-id/replay")
        assert response.status_code == 404
        assert "not found" in response.json()["error"]

    @_WITHOUT_DLQ
    def test_dlq_replay_unavailable(self, make_domain):
        response = _dlq_client(make_domain()).post("/api/dlq/some-id/replay")
        assert response.status_code == 503
        assert response.json()["error"] == "DLQ not available"

    def test_dlq_replay_handles_exception(self, test_domain):
        with _failing_capability_check(test_domain):
            response = _dlq_client(test_domain).post("/api/dlq/some-id/replay")
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to replay DLQ message"


class TestDLQReplayAllEndpoint:
    def test_dlq_replay_all_success(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        for _ in range(5):
            _add_dlq_message(redis_conn)

        response = _dlq_client(test_domain).post(
            "/api/dlq/replay-all?subscription=orders::order"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["status"] == "ok"
        assert data["replayed"] == 5
        assert data["target_stream"] == "orders::order"
        assert redis_conn.xlen("orders::order") == 5

    def test_dlq_replay_all_with_backfill(self, test_domain):
        redis_conn = _dlq_setup(test_domain, backfill=True)
        for _ in range(3):
            _add_dlq_message(redis_conn, "orders::order:dlq")
        for _ in range(2):
            _add_dlq_message(redis_conn, "orders::order:backfill:dlq")

        response = _dlq_client(test_domain).post(
            "/api/dlq/replay-all?subscription=orders::order"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["replayed"] == 5

    def test_dlq_replay_all_subscription_not_found(self, test_domain):
        _dlq_setup(test_domain)

        response = _dlq_client(test_domain).post(
            "/api/dlq/replay-all?subscription=nonexistent::stream"
        )
        assert response.status_code == 404
        assert "No subscription" in response.json()["error"]

    @_WITHOUT_DLQ
    def test_dlq_replay_all_unavailable(self, make_domain):
        response = _dlq_client(make_domain()).post(
            "/api/dlq/replay-all?subscription=orders::order"
        )
        assert response.status_code == 503
        assert response.json()["error"] == "DLQ not available"

    def test_dlq_replay_all_handles_exception(self, test_domain):
        with _failing_capability_check(test_domain):
            response = _dlq_client(test_domain).post(
                "/api/dlq/replay-all?subscription=orders::order"
            )
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to replay DLQ messages"


class TestDLQPurgeEndpoint:
    def test_dlq_purge_success(self, test_domain):
        redis_conn = _dlq_setup(test_domain)
        for _ in range(7):
            _add_dlq_message(redis_conn)

        response = _dlq_client(test_domain).delete(
            "/api/dlq?subscription=orders::order"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["status"] == "ok"
        assert data["purged"] == 7
        assert redis_conn.xlen("orders::order:dlq") == 0

    def test_dlq_purge_with_backfill(self, test_domain):
        redis_conn = _dlq_setup(test_domain, backfill=True)
        for _ in range(4):
            _add_dlq_message(redis_conn, "orders::order:dlq")
        for _ in range(3):
            _add_dlq_message(redis_conn, "orders::order:backfill:dlq")

        response = _dlq_client(test_domain).delete(
            "/api/dlq?subscription=orders::order"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["purged"] == 7

    def test_dlq_purge_subscription_not_found(self, test_domain):
        _dlq_setup(test_domain)

        response = _dlq_client(test_domain).delete(
            "/api/dlq?subscription=nonexistent::stream"
        )
        assert response.status_code == 404
        assert "No subscription" in response.json()["error"]

    @_WITHOUT_DLQ
    def test_dlq_purge_unavailable(self, make_domain):
        response = _dlq_client(make_domain()).delete(
            "/api/dlq?subscription=orders::order"
        )
        assert response.status_code == 503
        assert response.json()["error"] == "DLQ not available"

    def test_dlq_purge_handles_exception(self, test_domain):
        with _failing_capability_check(test_domain):
            response = _dlq_client(test_domain).delete(
                "/api/dlq?subscription=orders::order"
            )
        assert response.status_code == 500
        assert response.json()["error"] == "Failed to purge DLQ"


class _OrderAuditDLQHandler(
    EventHandler,
    part_of=_DLQOrder,
    stream_category="orders::order",
):
    @handle(_DLQOrderPlaced)
    def on_placed(self, event: _DLQOrderPlaced) -> None:
        pass


class _PartnerFeed(Subscriber, stream="partner-feed", broker="external"):
    def __call__(self, data: dict) -> None:
        pass


class _OrderMirror(Subscriber, stream="orders::order", broker="external"):
    """Reads an external stream with the name of the order stream category."""

    def __call__(self, data: dict) -> None:
        pass


_ORDER_DLQ = "orders::order:dlq"
_PARTNER_DLQ = "partner-feed:dlq"

_INLINE = {"provider": "inline"}
# Redis Pub/Sub has no DLQ capability. The broker never connects, because the
# endpoints call no method on a broker without the capability.
_PUBSUB = {"provider": "redis_pubsub", "URI": "redis://127.0.0.1:1/0"}
# Supports DLQs, and every call raises because nothing listens on the port.
_UNREACHABLE = {"provider": "redis", "URI": "redis://127.0.0.1:1/0"}


def _fail(broker, dlq_stream: str, minutes_ago: int = 0) -> str:
    """Put an entry on ``dlq_stream`` and return its DLQ ID."""
    failed_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return broker.publish(
        dlq_stream,
        {
            "name": "x",
            "_dlq_metadata": {
                "original_stream": dlq_stream.removesuffix(":dlq"),
                "failed_at": failed_at.isoformat(),
            },
        },
    )


def _messages(broker, stream: str) -> list[dict]:
    return [message for _, message in broker._adapter._messages.get(stream, [])]


def _dlq_ids(response) -> list[str]:
    assert response.status_code == 200
    return [entry["dlq_id"] for entry in response.json()["entries"]]


def _skip_warnings(caplog) -> list[tuple[str, str]]:
    return [
        (record.dlq_stream, record.broker)
        for record in caplog.records
        if record.message == "observatory.dlq_stream_skipped"
        and record.levelno == logging.WARNING
    ]


def _failed_brokers(caplog) -> list[str]:
    return [
        record.broker
        for record in caplog.records
        if record.message == "observatory.dlq_broker_failed"
        and record.levelno == logging.WARNING
        and record.exc_info
    ]


@pytest.fixture
def two_broker_domain():
    """Build a domain with a ``default`` and an ``external`` broker."""
    built: list[Domain] = []

    def build(default: dict, external: dict, *extra_elements: type) -> Domain:
        domain = Domain(name="TwoBrokers")
        built.append(domain)
        domain.config["brokers"] = {"default": default, "external": external}
        for element in (
            _DLQOrder,
            _DLQOrderPlaced,
            _OrderDLQHandler,
            _PartnerFeed,
            *extra_elements,
        ):
            domain.register(element)
        domain.init(traverse=False)
        return domain

    yield build
    for domain in built:
        domain.close()


@pytest.mark.no_test_domain
class TestEachDLQStreamIsReachedOnItsBroker:
    @pytest.fixture
    def domain(self, two_broker_domain):
        return two_broker_domain(_INLINE, _INLINE)

    @pytest.fixture
    def default(self, domain):
        return domain.brokers["default"]

    @pytest.fixture
    def external(self, domain):
        return domain.brokers["external"]

    @pytest.fixture
    def client(self, domain):
        return _dlq_client(domain)

    def test_list_shows_an_entry_on_a_named_broker(self, client, external):
        dlq_id = _fail(external, _PARTNER_DLQ)

        response = client.get("/api/dlq")

        assert _dlq_ids(response) == [dlq_id]
        assert response.json()["total_count"] == 1
        assert response.json()["entries"][0]["dlq_stream"] == _PARTNER_DLQ

    @pytest.mark.parametrize(
        ("order_age", "partner_age"), [(5, 1), (1, 5)], ids=["partner", "order"]
    )
    def test_list_merges_both_brokers_newest_first(
        self, client, default, external, order_age, partner_age
    ):
        ids_by_age = {
            order_age: _fail(default, _ORDER_DLQ, minutes_ago=order_age),
            partner_age: _fail(external, _PARTNER_DLQ, minutes_ago=partner_age),
        }

        response = client.get("/api/dlq")

        assert _dlq_ids(response) == [ids_by_age[1], ids_by_age[5]]
        assert response.json()["total_count"] == 2

    def test_offset_and_limit_apply_to_the_merged_list(self, client, default, external):
        _fail(default, _ORDER_DLQ, minutes_ago=4)
        second = _fail(external, _PARTNER_DLQ, minutes_ago=2)
        third = _fail(default, _ORDER_DLQ, minutes_ago=3)
        _fail(external, _PARTNER_DLQ, minutes_ago=1)

        response = client.get("/api/dlq?offset=1&limit=2")

        assert _dlq_ids(response) == [second, third]
        assert response.json()["total_count"] == 4

    def test_list_filters_by_a_subscription_on_a_named_broker(
        self, client, default, external
    ):
        _fail(default, _ORDER_DLQ)
        dlq_id = _fail(external, _PARTNER_DLQ)

        response = client.get("/api/dlq?subscription=partner-feed")

        assert _dlq_ids(response) == [dlq_id]
        assert response.json()["total_count"] == 1

    def test_list_leaves_out_a_same_named_stream_on_another_broker(
        self, client, default
    ):
        _fail(default, _PARTNER_DLQ)

        assert _dlq_ids(client.get("/api/dlq")) == []

    def test_inspect_finds_an_entry_on_a_named_broker(self, client, external):
        dlq_id = _fail(external, _PARTNER_DLQ)

        response = client.get(f"/api/dlq/{dlq_id}")

        assert response.status_code == 200
        assert response.json()["dlq_id"] == dlq_id
        assert response.json()["dlq_stream"] == _PARTNER_DLQ
        assert response.json()["payload"] == {"name": "x"}

    def test_replay_publishes_to_the_named_broker(self, client, default, external):
        dlq_id = _fail(external, _PARTNER_DLQ)

        response = client.post(f"/api/dlq/{dlq_id}/replay")

        assert response.status_code == 200
        assert response.json()["target_stream"] == "partner-feed"
        assert _messages(external, _PARTNER_DLQ) == []
        assert _messages(external, "partner-feed") == [{"name": "x"}]
        assert _messages(default, _PARTNER_DLQ) == []
        assert _messages(default, "partner-feed") == []

    def test_replay_all_acts_on_the_named_broker(self, client, default, external):
        _fail(default, _ORDER_DLQ)
        _fail(external, _PARTNER_DLQ)

        response = client.post("/api/dlq/replay-all?subscription=partner-feed")

        assert response.status_code == 200
        assert response.json()["replayed"] == 1
        assert _messages(external, _PARTNER_DLQ) == []
        assert _messages(external, "partner-feed") == [{"name": "x"}]
        assert _messages(default, "partner-feed") == []
        assert len(_messages(default, _ORDER_DLQ)) == 1

    def test_purge_acts_on_the_named_broker(self, client, default, external):
        _fail(default, _ORDER_DLQ)
        _fail(external, _PARTNER_DLQ)

        response = client.delete("/api/dlq?subscription=partner-feed")

        assert response.status_code == 200
        assert response.json()["purged"] == 1
        assert _messages(external, _PARTNER_DLQ) == []
        assert _messages(external, "partner-feed") == []
        assert len(_messages(default, _ORDER_DLQ)) == 1

    @pytest.mark.parametrize(
        ("method", "path"),
        [("POST", "/api/dlq/replay-all"), ("DELETE", "/api/dlq")],
        ids=["replay_all", "purge"],
    )
    def test_an_empty_subscription_changes_no_stream(
        self, client, default, external, method, path
    ):
        _fail(default, _ORDER_DLQ)
        _fail(external, _PARTNER_DLQ)

        response = client.request(method, path, params={"subscription": ""})

        assert response.status_code == 404
        assert len(_messages(default, _ORDER_DLQ)) == 1
        assert len(_messages(external, _PARTNER_DLQ)) == 1

    def test_list_with_an_empty_subscription_lists_every_stream(
        self, client, default, external
    ):
        order_id = _fail(default, _ORDER_DLQ, minutes_ago=2)
        partner_id = _fail(external, _PARTNER_DLQ, minutes_ago=1)

        response = client.get("/api/dlq", params={"subscription": ""})

        assert _dlq_ids(response) == [partner_id, order_id]

    def test_inspect_and_replay_act_on_the_first_match_in_discovery_order(
        self, client, default, external
    ):
        shared_id = _fail(default, _ORDER_DLQ)
        _fail(external, _PARTNER_DLQ)
        partner_entries = external._adapter._messages[_PARTNER_DLQ]
        partner_entries[0] = (shared_id, partner_entries[0][1])

        inspected = client.get(f"/api/dlq/{shared_id}")
        first = client.post(f"/api/dlq/{shared_id}/replay")

        assert inspected.json()["dlq_stream"] == _ORDER_DLQ
        assert first.json()["target_stream"] == "orders::order"
        assert _messages(default, _ORDER_DLQ) == []
        assert len(_messages(external, _PARTNER_DLQ)) == 1

        second = client.post(f"/api/dlq/{shared_id}/replay")

        assert second.json()["target_stream"] == "partner-feed"
        assert _messages(external, _PARTNER_DLQ) == []

    def test_no_stream_is_reported_as_skipped(self, client, external, caplog):
        dlq_id = _fail(external, _PARTNER_DLQ)

        assert _dlq_ids(client.get("/api/dlq")) == [dlq_id]
        assert _skip_warnings(caplog) == []


@pytest.mark.no_test_domain
class TestDLQStreamsSharedBySubscriptions:
    def test_list_shows_an_entry_once_when_two_handlers_share_the_stream(
        self, two_broker_domain
    ):
        domain = two_broker_domain(_INLINE, _INLINE, _OrderAuditDLQHandler)
        dlq_id = _fail(domain.brokers["default"], _ORDER_DLQ)

        response = _dlq_client(domain).get("/api/dlq?subscription=orders::order")

        assert _dlq_ids(response) == [dlq_id]
        assert response.json()["total_count"] == 1

    @pytest.fixture
    def mirrored(self, two_broker_domain):
        """Return a domain where both brokers hold a DLQ stream of the same name."""
        domain = two_broker_domain(_INLINE, _INLINE, _OrderMirror)
        _fail(domain.brokers["default"], _ORDER_DLQ, minutes_ago=2)
        _fail(domain.brokers["external"], _ORDER_DLQ, minutes_ago=1)
        return domain

    def test_list_reads_a_shared_stream_name_on_both_brokers(self, mirrored):
        response = _dlq_client(mirrored).get("/api/dlq?subscription=orders::order")

        external_entry, default_entry = (
            mirrored.brokers[name].dlq_list([_ORDER_DLQ])[0].dlq_id
            for name in ("external", "default")
        )
        assert _dlq_ids(response) == [external_entry, default_entry]

    def test_replay_all_replays_a_shared_stream_name_on_both_brokers(self, mirrored):
        response = _dlq_client(mirrored).post(
            "/api/dlq/replay-all?subscription=orders::order"
        )

        assert response.json()["replayed"] == 2
        for name in ("default", "external"):
            assert _messages(mirrored.brokers[name], _ORDER_DLQ) == []
            assert _messages(mirrored.brokers[name], "orders::order") == [{"name": "x"}]

    def test_purge_empties_a_shared_stream_name_on_both_brokers(self, mirrored):
        response = _dlq_client(mirrored).delete("/api/dlq?subscription=orders::order")

        assert response.json()["purged"] == 2
        for name in ("default", "external"):
            assert _messages(mirrored.brokers[name], _ORDER_DLQ) == []


@pytest.mark.no_test_domain
class TestDLQStreamsOnABrokerWithoutDLQSupport:
    def test_list_skips_the_stream_and_logs_one_warning(
        self, two_broker_domain, caplog
    ):
        domain = two_broker_domain(_INLINE, _PUBSUB)
        dlq_id = _fail(domain.brokers["default"], _ORDER_DLQ)

        response = _dlq_client(domain).get("/api/dlq")

        assert _dlq_ids(response) == [dlq_id]
        assert _skip_warnings(caplog) == [(_PARTNER_DLQ, "external")]

    def test_a_default_broker_without_support_does_not_hide_a_named_broker(
        self, two_broker_domain, caplog
    ):
        domain = two_broker_domain(_PUBSUB, _INLINE)
        dlq_id = _fail(domain.brokers["external"], _PARTNER_DLQ)

        response = _dlq_client(domain).get("/api/dlq")

        assert _dlq_ids(response) == [dlq_id]
        assert _skip_warnings(caplog) == [(_ORDER_DLQ, "default")]

    @pytest.mark.parametrize(
        ("default", "external", "subscription"),
        [
            pytest.param(_INLINE, _PUBSUB, "partner-feed", id="named_broker"),
            pytest.param(_PUBSUB, _INLINE, "unknown", id="unknown_subscription"),
        ],
    )
    @pytest.mark.parametrize(
        ("method", "path", "status", "error"),
        [
            ("GET", "/api/dlq", 501, "Broker does not support DLQ"),
            ("POST", "/api/dlq/replay-all", 503, "DLQ not available"),
            ("DELETE", "/api/dlq", 503, "DLQ not available"),
        ],
        ids=["list", "replay_all", "purge"],
    )
    def test_no_selected_stream_has_support(
        self,
        two_broker_domain,
        caplog,
        default,
        external,
        subscription,
        method,
        path,
        status,
        error,
    ):
        domain = two_broker_domain(default, external)

        response = _dlq_client(domain).request(
            method, path, params={"subscription": subscription}
        )

        assert response.status_code == status
        assert response.json() == {"error": error}
        assert _skip_warnings(caplog) == []

    @pytest.mark.parametrize(
        ("method", "suffix"), [("GET", ""), ("POST", "/replay")], ids=["get", "replay"]
    )
    def test_an_entry_is_reached_by_id_beside_a_skipped_stream(
        self, two_broker_domain, caplog, method, suffix
    ):
        domain = two_broker_domain(_INLINE, _PUBSUB)
        dlq_id = _fail(domain.brokers["default"], _ORDER_DLQ)

        response = _dlq_client(domain).request(method, f"/api/dlq/{dlq_id}{suffix}")

        assert response.status_code == 200
        assert _skip_warnings(caplog) == [(_PARTNER_DLQ, "external")]

    @pytest.mark.parametrize(
        ("method", "path", "count_field"),
        [
            ("POST", "/api/dlq/replay-all", "replayed"),
            ("DELETE", "/api/dlq", "purged"),
        ],
        ids=["replay_all", "purge"],
    )
    def test_a_bulk_action_serves_the_streams_that_have_support(
        self, two_broker_domain, caplog, method, path, count_field
    ):
        domain = two_broker_domain(_INLINE, _PUBSUB, _OrderMirror)
        _fail(domain.brokers["default"], _ORDER_DLQ)

        response = _dlq_client(domain).request(
            method, path, params={"subscription": "orders::order"}
        )

        assert response.status_code == 200
        assert response.json()[count_field] == 1
        assert _messages(domain.brokers["default"], _ORDER_DLQ) == []
        assert _skip_warnings(caplog) == [(_ORDER_DLQ, "external")]


@pytest.mark.no_test_domain
def test_dlq_list_is_empty_for_a_domain_without_handlers():
    domain = Domain(name="NoHandlers")
    domain.init(traverse=False)
    try:
        response = _dlq_client(domain).get("/api/dlq")

        assert response.status_code == 200
        assert response.json() == {"entries": [], "total_count": 0}
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestDLQListWithAnUnreachableBroker:
    def test_a_failed_named_broker_does_not_hide_the_default_broker(
        self, two_broker_domain, caplog
    ):
        domain = two_broker_domain(_INLINE, _UNREACHABLE)
        dlq_id = _fail(domain.brokers["default"], _ORDER_DLQ)

        response = _dlq_client(domain).get("/api/dlq")

        assert _dlq_ids(response) == [dlq_id]
        assert response.json()["total_count"] == 1
        assert _failed_brokers(caplog) == ["external"]

    def test_a_failed_default_broker_is_an_error(self, two_broker_domain, caplog):
        domain = two_broker_domain(_UNREACHABLE, _INLINE)
        _fail(domain.brokers["external"], _PARTNER_DLQ)

        response = _dlq_client(domain).get("/api/dlq")

        assert response.status_code == 500
        assert response.json() == {"error": "Failed to list DLQ messages"}
        assert _failed_brokers(caplog) == []

    def test_the_only_selected_broker_failing_is_an_error(
        self, two_broker_domain, caplog
    ):
        domain = two_broker_domain(_INLINE, _UNREACHABLE)

        response = _dlq_client(domain).get("/api/dlq?subscription=partner-feed")

        assert response.status_code == 500
        assert response.json() == {"error": "Failed to list DLQ messages"}
        assert _failed_brokers(caplog) == []

    def test_no_broker_is_reported_as_failed_when_each_one_answers(
        self, two_broker_domain, caplog
    ):
        domain = two_broker_domain(_INLINE, _INLINE)
        dlq_id = _fail(domain.brokers["external"], _PARTNER_DLQ)

        assert _dlq_ids(_dlq_client(domain).get("/api/dlq")) == [dlq_id]
        assert _failed_brokers(caplog) == []


class TestWorkersEndpointGrouping:
    """/api/workers groups consumers into workers and counts their throughput.

    Redis replies come from a stand-in client, so each test sets the consumer
    names, idle times and trace entries exactly.
    """

    def test_workers_returns_empty_list_when_no_consumers(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)
        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = []
        redis_conn.xrange.return_value = []

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/workers")
        assert response.status_code == 200
        data = response.json()
        assert data["workers"] == []
        assert data["count"] == 0
        assert "timestamp" in data

    def test_workers_groups_consumers_by_hostname_pid(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)

        redis_conn.scan.return_value = (
            0,
            [b"orders::order", b"inventory::product"],
        )
        redis_conn.xinfo_groups.side_effect = [
            [{"name": "OrderHandler", "pending": 0, "lag": 0}],
            [{"name": "InventoryHandler", "pending": 0, "lag": 0}],
        ]
        # ``host1-1000`` has a consumer in both groups. ``host2-2000`` has one consumer, in
        # ``OrderHandler``.
        redis_conn.xinfo_consumers.side_effect = [
            [
                {"name": "OrderHandler-host1-1000-aaa111", "pending": 2, "idle": 500},
                {"name": "OrderHandler-host2-2000-bbb222", "pending": 1, "idle": 300},
            ],
            [
                {
                    "name": "InventoryHandler-host1-1000-ccc333",
                    "pending": 3,
                    "idle": 400,
                },
            ],
        ]
        redis_conn.xrange.return_value = []

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/workers")
        assert response.status_code == 200
        data = response.json()

        assert data["count"] == 2
        workers_by_id = {w["worker_id"]: w for w in data["workers"]}

        w1 = workers_by_id["host1-1000"]
        assert w1["hostname"] == "host1"
        assert w1["pid"] == 1000
        assert w1["subscription_count"] == 2
        assert w1["total_pending"] == 5
        assert len(w1["subscriptions"]) == 2

        w2 = workers_by_id["host2-2000"]
        assert w2["hostname"] == "host2"
        assert w2["pid"] == 2000
        assert w2["subscription_count"] == 1
        assert w2["total_pending"] == 1

    def test_workers_computes_throughput_from_trace_stream(self, test_domain):
        import time as time_mod

        redis_conn = _stand_in_redis(test_domain)

        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "OrderHandler", "pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            {"name": "OrderHandler-host1-1000-abc123", "pending": 0, "idle": 100}
        ]

        # Both completed traces are from the last five minutes.
        now_ms = int(time_mod.time() * 1000)
        trace1 = json.dumps(
            {
                "event": "handler.completed",
                "worker_id": "OrderHandler-host1-1000-abc123",
            }
        )
        trace2 = json.dumps(
            {
                "event": "handler.completed",
                "worker_id": "OrderHandler-host1-1000-abc123",
            }
        )
        trace_skip = json.dumps(
            {"event": "handler.started", "worker_id": "OrderHandler-host1-1000-abc123"}
        )

        redis_conn.xrange.return_value = [
            (f"{now_ms - 2000}-0".encode(), {b"data": trace1.encode()}),
            (f"{now_ms - 1500}-0".encode(), {b"data": trace2.encode()}),
            (f"{now_ms - 1000}-0".encode(), {b"data": trace_skip.encode()}),
        ]

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/workers")
        assert response.status_code == 200
        data = response.json()

        assert data["count"] == 1
        worker = data["workers"][0]
        assert worker["worker_id"] == "host1-1000"

        tp = worker["throughput"]
        assert tp["window_seconds"] == 300
        assert tp["bucket_seconds"] == 10
        assert isinstance(tp["counts"], list)
        assert len(tp["counts"]) == 30
        # Only ``handler.completed`` traces count, so the ``handler.started`` trace is left out.
        assert tp["total"] == 2
        # Worker should be active because of throughput
        assert worker["status"] == "active"

    def test_workers_handles_trace_stream_exception_gracefully(self, test_domain):
        redis_conn = _stand_in_redis(test_domain)

        redis_conn.scan.return_value = (0, [b"orders::order"])
        redis_conn.xinfo_groups.return_value = [
            {"name": "OrderHandler", "pending": 0, "lag": 0}
        ]
        redis_conn.xinfo_consumers.return_value = [
            {"name": "OrderHandler-host1-1000-abc123", "pending": 0, "idle": 100}
        ]
        redis_conn.xrange.side_effect = Exception("NOGROUP No such stream")

        observatory = Observatory(domains=[test_domain])
        client = TestClient(observatory.app)

        response = client.get("/api/workers")
        assert response.status_code == 200
        data = response.json()

        assert data["count"] == 1
        worker = data["workers"][0]
        assert worker["worker_id"] == "host1-1000"
        assert worker["throughput"]["total"] == 0
        assert all(c == 0 for c in worker["throughput"]["counts"])


class TestTraceReadErrorPaths:
    @pytest.fixture(autouse=True)
    def _domain(self, test_domain):
        self.domain = test_domain

    def _client(self) -> TestClient:
        observatory = Observatory(domains=[self.domain])
        return TestClient(observatory.app)

    def test_failed_traces_accepts_utc_z_timestamps(self):
        redis_conn = MagicMock()
        redis_conn.xrange.return_value = []

        with patch(
            "protean.server.observatory.api._get_redis", return_value=redis_conn
        ):
            response = self._client().get(
                "/api/traces/failed",
                params={"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:01:00Z"},
            )

        assert response.status_code == 200
        redis_conn.xrange.assert_called_once()
        assert redis_conn.xrange.call_args.kwargs == {
            "min": "1767225600000",
            "max": "1767225660000",
        }

    def test_failed_traces_skip_entries_without_data_or_with_bad_json(self):
        redis_conn = MagicMock()
        redis_conn.xrange.return_value = [
            (b"1-0", {b"other": b"x"}),
            (b"2-0", {b"data": b"{not json"}),
            (b"3-0", {b"data": json.dumps({"event": "handler.failed"}).encode()}),
        ]

        with patch(
            "protean.server.observatory.api._get_redis", return_value=redis_conn
        ):
            response = self._client().get("/api/traces/failed")

        assert response.status_code == 200
        body = response.json()
        assert body["total_count"] == 1
        assert body["traces"][0]["_stream_id"] == "3-0"

    def test_failed_traces_logs_traceback_when_stream_read_fails(self, caplog):
        redis_conn = MagicMock()
        redis_conn.xrange.side_effect = RuntimeError("connection lost")

        with patch(
            "protean.server.observatory.api._get_redis", return_value=redis_conn
        ):
            response = self._client().get("/api/traces/failed")

        assert response.status_code == 500
        assert response.json()["error"] == "Failed to read traces"
        records = [
            r
            for r in caplog.records
            if r.getMessage() == "Error reading trace stream for failed traces"
        ]
        assert len(records) == 1
        assert records[0].exc_info is not None
        assert str(records[0].exc_info[1]) == "connection lost"

    def test_trace_detail_logs_traceback_when_stream_read_fails(self, caplog):
        redis_conn = MagicMock()
        redis_conn.xrange.side_effect = RuntimeError("connection lost")

        with patch(
            "protean.server.observatory.api._get_redis", return_value=redis_conn
        ):
            response = self._client().get("/api/traces/1-0")

        assert response.status_code == 500
        assert response.json()["error"] == "Failed to read trace"
        records = [
            r for r in caplog.records if r.getMessage() == "Error reading trace 1-0"
        ]
        assert len(records) == 1
        assert records[0].exc_info is not None
        assert str(records[0].exc_info[1]) == "connection lost"
