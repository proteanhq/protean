"""Trace routes and the trace stream answer an unreachable Redis as they answer no Redis.

A route on a domain whose Redis broker points at a port where nothing listens
returns the same 503 body as a route on a domain with no Redis broker. Any
other Redis error keeps the route's 500. No test needs a running Redis.
"""

import logging
from unittest.mock import MagicMock

import pytest
import redis
from fastapi.testclient import TestClient

from protean import Domain
from protean.server.observatory import Observatory
from protean.server.observatory.api import _get_redis, _traces_overview
from protean.server.observatory.sse import _format_sse

_UNREACHABLE_REDIS = {"provider": "redis", "URI": "redis://127.0.0.1:1/0"}
_API_LOGGER = "protean.server.observatory.api"
_SSE_LOGGER = "protean.server.observatory.sse"
_ERROR_EVENT = _format_sse({"error": "Redis not available"}, event_type="error")

# (method, path, the 503 body a domain with no Redis broker gets)
_ROUTES = [
    (
        "GET",
        "/api/traces",
        {"traces": [], "count": 0, "error": "Redis not available"},
    ),
    ("GET", "/api/traces/overview", {"error": "Redis not available"}),
    ("GET", "/api/traces/stats", {"error": "Redis not available"}),
    ("GET", "/api/traces/timeline", {"error": "Redis not available"}),
    (
        "GET",
        "/api/traces/failed",
        {"traces": [], "total_count": 0, "error": "Redis not available"},
    ),
    ("GET", "/api/traces/1-0", {"error": "Redis not available"}),
    ("DELETE", "/api/traces", {"error": "Redis not available"}),
]
_ROUTE_IDS = [f"{method} {path}" for method, path, _ in _ROUTES]

# (method, path, the Redis call it makes, the start of the DEBUG message it logs)
_DEBUG_MESSAGES = [
    ("GET", "/api/traces", "xrevrange", "Could not read trace stream"),
    ("GET", "/api/traces/overview", "xrange", "Could not read trace overview"),
    ("GET", "/api/traces/stats", "xrange", "Could not read trace overview"),
    ("GET", "/api/traces/timeline", "xrange", "Could not read trace overview"),
    ("GET", "/api/traces/failed", "xrange", "Could not read failed traces"),
    ("GET", "/api/traces/1-0", "xrange", "Could not read trace 1-0"),
    ("DELETE", "/api/traces", "delete", "Could not delete trace stream"),
]

# (method, path, the Redis call it makes, the 500 body it returns today)
_FAILING_READS = [
    (
        "GET",
        "/api/traces",
        "xrevrange",
        {"traces": [], "count": 0, "error": "Failed to read traces"},
    ),
    ("GET", "/api/traces/overview", "xrange", {"error": "Failed to read traces"}),
    ("GET", "/api/traces/stats", "xrange", {"error": "Failed to read traces"}),
    ("GET", "/api/traces/timeline", "xrange", {"error": "Failed to read traces"}),
    (
        "GET",
        "/api/traces/failed",
        "xrange",
        {"traces": [], "total_count": 0, "error": "Failed to read traces"},
    ),
    ("GET", "/api/traces/1-0", "xrange", {"error": "Failed to read trace"}),
    ("DELETE", "/api/traces", "delete", {"error": "Failed to delete traces"}),
]


def _domain(name: str, broker: dict) -> Domain:
    domain = Domain(name=name, config={"brokers": {"default": broker}})
    domain.init(traverse=False)
    return domain


def _unreachable_domain() -> Domain:
    return _domain("unreachable", _UNREACHABLE_REDIS)


def _domain_with_fake_redis() -> tuple[Domain, MagicMock]:
    """A real domain on the Redis broker, with a fake Redis client under it."""
    domain = _domain("fake", _UNREACHABLE_REDIS)
    fake_redis = MagicMock(spec=redis.Redis)
    domain.brokers.get("default")._adapter.redis_instance = fake_redis
    return domain, fake_redis


def _client(domain: Domain) -> TestClient:
    return TestClient(Observatory(domains=[domain]).app)


@pytest.mark.no_test_domain
class TestTraceRoutesWithUnreachableRedis:
    def test_the_domain_has_a_redis_client(self):
        assert isinstance(_get_redis([_unreachable_domain()]), redis.Redis)

    @pytest.mark.parametrize("method, path, body", _ROUTES, ids=_ROUTE_IDS)
    def test_route_returns_the_no_redis_503(self, method, path, body):
        response = _client(_unreachable_domain()).request(method, path)
        no_redis = _client(_domain("no-redis", {"provider": "inline"})).request(
            method, path
        )

        assert response.status_code == 503
        assert response.json() == body
        assert no_redis.status_code == 503
        assert response.json() == no_redis.json()

    def test_overview_caches_no_503(self):
        cache: dict = {}

        response = _traces_overview([_unreachable_domain()], cache, "5m")

        assert response.status_code == 503
        assert cache == {}


@pytest.mark.no_test_domain
class TestTraceRoutesWithAConnectionError:
    """A ``ConnectionError`` subclass, such as a rejected password, gets the 503 too."""

    @pytest.mark.parametrize(
        "error",
        [
            redis.exceptions.ConnectionError("Connection refused"),
            redis.exceptions.AuthenticationError("invalid password"),
        ],
        ids=["connection", "authentication"],
    )
    @pytest.mark.parametrize(
        "method, path, call, prefix", _DEBUG_MESSAGES, ids=_ROUTE_IDS
    )
    def test_route_returns_503_and_logs_the_error_at_debug(
        self, caplog, error, method, path, call, prefix
    ):
        caplog.set_level(logging.DEBUG, logger=_API_LOGGER)
        domain, fake_redis = _domain_with_fake_redis()
        getattr(fake_redis, call).side_effect = error

        response = _client(domain).request(method, path)

        assert response.status_code == 503
        assert response.json()["error"] == "Redis not available"
        api_records = [r for r in caplog.records if r.name == _API_LOGGER]
        assert [(r.levelno, r.getMessage()) for r in api_records] == [
            (logging.DEBUG, f"{prefix}: {error}")
        ]
        assert api_records[0].exc_info is None
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.mark.no_test_domain
class TestTraceRoutesWithOtherRedisErrors:
    @pytest.mark.parametrize(
        "error",
        [Exception("boom"), redis.exceptions.TimeoutError("timed out")],
        ids=["exception", "timeout"],
    )
    @pytest.mark.parametrize("method, path, call, body", _FAILING_READS, ids=_ROUTE_IDS)
    def test_route_returns_500(self, caplog, error, method, path, call, body):
        caplog.set_level(logging.DEBUG, logger=_API_LOGGER)
        domain, fake_redis = _domain_with_fake_redis()
        getattr(fake_redis, call).side_effect = error

        response = _client(domain).request(method, path)

        assert response.status_code == 500
        assert response.json() == body
        errors = [r for r in caplog.records if r.name == _API_LOGGER]
        assert len(errors) == 1
        assert errors[0].levelno == logging.ERROR
        assert errors[0].exc_info is not None


def _fake_pubsub(fake_redis: MagicMock, get_message_error: Exception) -> MagicMock:
    """A fake pub/sub whose ``get_message`` raises, on a dead connection."""
    pubsub = MagicMock()
    pubsub.get_message.side_effect = get_message_error
    pubsub.unsubscribe.side_effect = redis.exceptions.ConnectionError("dropped")
    fake_redis.pubsub.return_value = pubsub
    return pubsub


@pytest.mark.no_test_domain
class TestTraceStreamWithUnreachableRedis:
    def test_stream_sends_one_error_event_and_ends(self):
        response = _client(_unreachable_domain()).get("/stream")

        assert response.status_code == 200
        assert response.text == _ERROR_EVENT

    def test_stream_that_loses_redis_sends_the_error_event_and_ends(self, caplog):
        domain, fake_redis = _domain_with_fake_redis()
        pubsub = _fake_pubsub(
            fake_redis, redis.exceptions.ConnectionError("Connection lost")
        )

        with caplog.at_level(logging.DEBUG, logger=_SSE_LOGGER):
            response = _client(domain).get("/stream")

        assert response.status_code == 200
        assert response.text == _ERROR_EVENT
        pubsub.subscribe.assert_called_once()
        pubsub.close.assert_called_once()
        sse_records = [r for r in caplog.records if r.name == _SSE_LOGGER]
        assert [(r.levelno, r.getMessage()) for r in sse_records] == [
            (logging.DEBUG, "Could not read trace channel: Connection lost"),
            (logging.DEBUG, "Could not unsubscribe from trace channel: dropped"),
        ]
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]

    def test_stream_raises_an_error_that_is_not_a_connection_error(self):
        domain, fake_redis = _domain_with_fake_redis()
        pubsub = _fake_pubsub(fake_redis, RuntimeError("boom"))

        with pytest.raises(RuntimeError, match="boom"):
            _client(domain).get("/stream")

        pubsub.close.assert_called_once()

    def test_unsubscribe_error_that_is_not_a_connection_error_still_closes(self):
        domain, fake_redis = _domain_with_fake_redis()
        pubsub = _fake_pubsub(
            fake_redis, redis.exceptions.ConnectionError("Connection lost")
        )
        pubsub.unsubscribe.side_effect = RuntimeError("unsubscribe failed")

        with pytest.raises(RuntimeError, match="unsubscribe failed"):
            _client(domain).get("/stream")

        pubsub.close.assert_called_once()
