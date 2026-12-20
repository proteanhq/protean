import asyncio
import contextlib
import json
import logging
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from protean import Aggregate, Event, EventHandler, Subscriber
from protean.domain import Domain
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.server.health import (
    HealthServer,
    _check_liveness,
    _check_readiness,
    _json_response,
    _parse_request_line,
    _SubscriptionBlockRefresher,
)
from protean.server.observatory.metrics import (
    _register_infrastructure_gauges,
    _scrape_cache,
)
from protean.server.outbox_processor import OutboxProcessor
from protean.server.subscription.broker_subscription import BrokerSubscription
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
)
from protean.server.subscription.profiles import CircuitBreakerState
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.server.subscription_status import SubscriptionStatus
from protean.utils import fqn
from protean.utils.mixins import handle
from tests.shared import FrozenClock
from tests.support.waiting import wait_for_event


async def _readiness(engine, **kwargs):
    """Collect the block once, then run the probe with it.

    HealthServer refreshes the block in the background. Its probe reads the
    block from memory. One collection per call keeps each test deterministic.
    """
    refresher = _SubscriptionBlockRefresher(engine, **kwargs)
    await refresher._refresh_once()
    return await _check_readiness(engine, refresher.block)


class TestParseRequestLine:
    @pytest.mark.parametrize(
        "data, expected",
        [
            (b"GET /healthz HTTP/1.1\r\nHost: localhost\r\n\r\n", ("GET", "/healthz")),
            (b"POST /readyz HTTP/1.1\r\n\r\n", ("POST", "/readyz")),
            (b"", ("", "")),
        ],
    )
    def test_parse_request_line(self, data, expected):
        assert _parse_request_line(data) == expected


class TestJsonResponse:
    def test_200_response(self):
        resp = _json_response(200, {"status": "ok"})
        assert b"HTTP/1.1 200 OK" in resp
        assert b"Content-Type: application/json" in resp
        assert b'{"status": "ok"}' in resp

    def test_503_response(self):
        resp = _json_response(503, {"status": "degraded"})
        assert b"HTTP/1.1 503 Service Unavailable" in resp
        assert b'{"status": "degraded"}' in resp


class TestCheckLiveness:
    @pytest.mark.no_test_domain
    def test_liveness_returns_ok(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            result = _check_liveness(engine)
            assert result["status"] == "ok"
            assert result["checks"]["event_loop"] == "responsive"


class TestCheckReadiness:
    @pytest.mark.no_test_domain
    async def test_readiness_unavailable_when_shutting_down(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            engine.shutting_down = True
            result = await _readiness(engine)
            assert result["status"] == "unavailable"
            assert result["checks"]["shutting_down"] is True

    @pytest.mark.no_test_domain
    async def test_readiness_unavailable_when_draining(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            engine.draining = True
            result = await _readiness(engine)
            assert result["status"] == "unavailable"
            assert result["checks"]["draining"] is True
            # A draining pod finishes its in-flight work and is not shutting
            # down.
            assert "shutting_down" not in result["checks"]

    @pytest.mark.no_test_domain
    async def test_readiness_ok_with_memory_adapters(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            assert engine.draining is False
            result = await _readiness(engine)
            assert result["status"] == "ok"
            checks = result["checks"]
            assert checks["shutting_down"] is False
            assert checks["draining"] is False
            assert "providers" in checks
            assert "brokers" in checks
            assert "event_store" in checks
            assert "caches" in checks
            assert checks["subscriptions"]["total"] == 0
            # Memory adapters are always alive.
            for provider_status in checks["providers"].values():
                assert provider_status == "ok"
            assert checks["event_store"] == "ok"


class TestHealthServerConfig:
    @pytest.mark.no_test_domain
    def test_default_config(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server
            assert hs.enabled is True
            assert hs.host == "127.0.0.1"
            assert hs.port == 8080
            assert hs.port_auto_increment is False

    @pytest.mark.no_test_domain
    def test_custom_config(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        domain.config["server"]["health"] = {
            "enabled": False,
            "host": "0.0.0.0",
            "port": 9090,
            "port_auto_increment": True,
        }
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server
            assert hs.enabled is False
            assert hs.host == "0.0.0.0"
            assert hs.port == 9090
            assert hs.port_auto_increment is True

    @pytest.mark.no_test_domain
    def test_disabled_server_does_not_start(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        domain.config["server"]["health"]["enabled"] = False
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server
            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(hs.start())
                assert hs._server is None
            finally:
                loop.close()


def _fetch_health(
    loop, port: int, method: str = "GET", path: str = "/healthz"
) -> bytes:
    async def _do_fetch():
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
        await writer.drain()
        data = await reader.read(4096)
        writer.close()
        await writer.wait_closed()
        return data

    return loop.run_until_complete(_do_fetch())


def _parse_http(response: bytes) -> tuple[str, dict]:
    header_part, _, body = response.partition(b"\r\n\r\n")
    status_line = header_part.split(b"\r\n", 1)[0].decode()
    return status_line, json.loads(body)


@contextlib.contextmanager
def _serving(domain):
    """Run a HealthServer on a free port and yield its engine, server, loop and port.

    *domain* must be initialised.
    """
    domain.config["server"]["health"]["port"] = 0
    try:
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server
            loop = asyncio.new_event_loop()
            loop.run_until_complete(hs.start())
            try:
                yield engine, hs, loop, hs._server.sockets[0].getsockname()[1]
            finally:
                loop.run_until_complete(hs.stop())
                loop.close()
    finally:
        domain.close()


@pytest.fixture
def health_server():
    domain = Domain(name="Test")
    domain.init(traverse=False)
    with _serving(domain) as running:
        yield running


@pytest.mark.no_test_domain
class TestHealthServerIntegration:
    def test_start_and_stop(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        domain.config["server"]["health"]["port"] = 0
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server

            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(hs.start())
                assert hs._server is not None
                assert hs._server.is_serving()
                loop.run_until_complete(hs.stop())
                assert hs._server is None
            finally:
                loop.close()

    @pytest.mark.parametrize("path", ["/healthz", "/livez"])
    def test_liveness_paths_return_200_ok(self, health_server, path):
        _, _, loop, port = health_server
        status, body = _parse_http(_fetch_health(loop, port, path=path))
        assert "200 OK" in status
        assert body["status"] == "ok"

    def test_readyz_returns_200_with_checks(self, health_server):
        _, _, loop, port = health_server
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "200 OK" in status
        assert body["status"] == "ok"
        assert "providers" in body["checks"]
        assert "brokers" in body["checks"]
        assert "event_store" in body["checks"]
        assert "caches" in body["checks"]

    def test_readyz_carries_the_subscription_block_over_http(self):
        domain = _handler_domain()
        with _serving(domain) as (engine, hs, loop, port):
            # The server's background refresh starts with the server and reads
            # the engine's original subscription, which has no breaker.  Stop
            # it, or its result can land after the refresh below and replace it.
            loop.run_until_complete(hs._subscriptions.stop())
            engine._subscriptions[HANDLER] = _breaker_subscription(
                engine, CircuitBreakerState.CLOSED
            )
            _write_events(domain, 5)
            _set_lag(domain, 4)

            loop.run_until_complete(hs._subscriptions._refresh_once())
            status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))

        assert "200 OK" in status
        subscriptions = body["checks"]["subscriptions"]
        assert subscriptions["total"] == 1
        assert subscriptions["details"][0]["lag"] == 4
        assert subscriptions["details"][0]["status"] == "lagging"
        assert subscriptions["details"][0]["circuit_state"] == "closed"

    def test_readyz_503_when_shutting_down(self, health_server):
        engine, _, loop, port = health_server
        engine.shutting_down = True
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "503 Service Unavailable" in status
        assert body["status"] == "unavailable"

    def test_drainz_drains_this_worker_and_logs_it(self, health_server, caplog):
        # Each worker process has its own Engine and draining flag, so a POST
        # drains one worker. Under --workers N the caller posts to every
        # worker's port. The caller tells the workers apart by the pid in each
        # reply. A drain takes a worker out of service, so the
        # log record with the pid is the audit trail.
        engine, _, loop, port = health_server
        assert engine.draining is False
        with caplog.at_level(logging.INFO, logger="protean.server.health"):
            status, body = _parse_http(
                _fetch_health(loop, port, method="POST", path="/drainz")
            )
        assert "200 OK" in status
        assert body["status"] == "draining"
        assert body["pid"] == os.getpid()
        assert engine.draining is True

        records = [r for r in caplog.records if r.message == "engine.drain_requested"]
        assert len(records) == 1
        assert records[0].pid == os.getpid()

    def test_drainz_reports_drained_once_no_batch_is_in_flight(self, health_server):
        # A caller posts until ``drained`` reads true, then sends SIGTERM.
        engine, _, loop, port = health_server
        with engine.batch_in_flight():
            _, during = _parse_http(
                _fetch_health(loop, port, method="POST", path="/drainz")
            )
        _, after = _parse_http(_fetch_health(loop, port, method="POST", path="/drainz"))

        assert during["drained"] is False
        assert after["drained"] is True

    def test_non_draining_request_logs_nothing(self, health_server, caplog):
        engine, _, loop, port = health_server
        with caplog.at_level(logging.INFO, logger="protean.server.health"):
            _parse_http(_fetch_health(loop, port, path="/readyz"))
            _parse_http(_fetch_health(loop, port, method="POST", path="/readyz"))
            _parse_http(_fetch_health(loop, port, method="GET", path="/drainz"))

        assert engine.draining is False
        assert not [r for r in caplog.records if r.message == "engine.drain_requested"]

    def test_readyz_503_when_draining(self, health_server):
        _, _, loop, port = health_server
        _parse_http(_fetch_health(loop, port, method="POST", path="/drainz"))
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "503 Service Unavailable" in status
        assert body["status"] == "unavailable"
        assert body["checks"]["draining"] is True
        assert "shutting_down" not in body["checks"]

    @pytest.mark.parametrize("path", ["/healthz", "/livez"])
    def test_liveness_200_while_draining(self, health_server, path):
        engine, _, loop, port = health_server
        _parse_http(_fetch_health(loop, port, method="POST", path="/drainz"))
        # Without this check, a 405 on /drainz would let the test pass with no
        # drain.
        assert engine.draining is True
        status, body = _parse_http(_fetch_health(loop, port, path=path))
        assert "200 OK" in status
        assert body["status"] == "ok"

    def test_get_drainz_returns_404(self, health_server):
        engine, _, loop, port = health_server
        status, _ = _parse_http(_fetch_health(loop, port, method="GET", path="/drainz"))
        # A GET misses the POST /drainz branch and the 405 branch for other
        # methods, so it gets the unknown-path 404.
        assert "404" in status
        assert engine.draining is False

    def test_post_readyz_still_405(self, health_server):
        engine, _, loop, port = health_server
        status, _ = _parse_http(
            _fetch_health(loop, port, method="POST", path="/readyz")
        )
        assert "405" in status
        assert engine.draining is False

    def test_empty_request_handled_gracefully(self, health_server):
        _, _, loop, port = health_server

        async def _send_empty():
            _reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            await writer.wait_closed()

        loop.run_until_complete(_send_empty())

    def test_readyz_degraded_when_provider_fails(self, health_server):
        engine, _, loop, port = health_server
        for provider in engine.domain.databases.values():
            provider.ping = lambda: False
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "503" in status
        assert body["status"] == "degraded"

    def test_readyz_degraded_when_broker_fails(self, health_server):
        engine, _, loop, port = health_server
        for broker in engine.domain.brokers.values():
            broker.ping = lambda: False
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "503" in status
        assert body["status"] == "degraded"

    def test_readyz_degraded_when_event_store_fails(self, health_server):
        engine, _, loop, port = health_server

        def _raise(*a, **kw):
            raise ConnectionError("unreachable")

        engine.domain.event_store._adapter.ping = _raise
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "503" in status
        assert body["checks"]["event_store"] == "unavailable"

    def test_readyz_degraded_when_cache_fails(self, health_server):
        engine, _, loop, port = health_server

        def _raise():
            raise ConnectionError("cache down")

        for cache in engine.domain.caches.values():
            cache.ping = _raise
        status, body = _parse_http(_fetch_health(loop, port, path="/readyz"))
        assert "503" in status
        assert body["status"] == "degraded"


@pytest.mark.no_test_domain
class TestHealthServerEdgeCases:
    def test_config_fallback_on_broken_config(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            domain.config["server"] = "not-a-table"
            hs = HealthServer(engine)
            assert hs.enabled is True
            assert hs.host == "127.0.0.1"
            assert hs.port == 8080
            assert hs.port_auto_increment is False

    def test_start_fails_gracefully_on_port_conflict(self, caplog):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        domain.config["server"]["health"]["port"] = 0
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server

            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(hs.start())
                port = hs._server.sockets[0].getsockname()[1]

                hs2 = HealthServer(engine)
                hs2.port = port
                with caplog.at_level(logging.WARNING, logger="protean.server.health"):
                    loop.run_until_complete(hs2.start())
                assert hs2._server is None
                assert [
                    record.levelno
                    for record in caplog.records
                    if record.getMessage().startswith(
                        f"Failed to start health check server on 127.0.0.1 (port {port}):"
                    )
                ] == [logging.WARNING]
            finally:
                loop.run_until_complete(hs.stop())
                loop.close()

    def test_auto_increment_binds_next_free_port(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        domain.config["server"]["health"]["port"] = 0
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            # With port 0, the first server binds an ephemeral port.
            hs = engine._health_server

            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(hs.start())
                taken = hs.port

                hs2 = HealthServer(engine)
                hs2.port = taken
                hs2.port_auto_increment = True
                loop.run_until_complete(hs2.start())
                try:
                    assert hs2._server is not None
                    assert hs2._server.is_serving()
                    assert hs2.port > taken
                    assert hs2.port == hs2._server.sockets[0].getsockname()[1]
                finally:
                    loop.run_until_complete(hs2.stop())
            finally:
                loop.run_until_complete(hs.stop())
                loop.close()

    def test_out_of_range_port_is_handled_gracefully(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            hs = engine._health_server
            # asyncio raises ValueError for a port past 65535, where a bind
            # conflict raises OSError.
            hs.port = 70000

            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(hs.start())
                assert hs._server is None
            finally:
                loop.close()

    def test_auto_increment_gives_up_after_max_attempts(self):
        import protean.server.health as health_module

        domain = Domain(name="Test")
        domain.init(traverse=False)
        domain.config["server"]["health"]["port"] = 0
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            occupied = engine._health_server

            loop = asyncio.new_event_loop()
            try:
                loop.run_until_complete(occupied.start())
                taken = occupied.port

                hs = HealthServer(engine)
                hs.port = taken
                hs.port_auto_increment = True
                # Only allow the single taken port to be attempted, so the
                # scan exhausts and returns without binding.
                with patch.object(health_module, "_MAX_PORT_ATTEMPTS", 1):
                    loop.run_until_complete(hs.start())
                assert hs._server is None
            finally:
                loop.run_until_complete(occupied.stop())
                loop.close()


def _finished_task(outcome):
    """Run a real task to completion and return it.

    *outcome* is ``"raises"``, ``"cancelled"`` or ``"succeeds"``.
    """

    async def _body():
        if outcome == "raises":
            raise OSError("bind failed")
        if outcome == "cancelled":
            await asyncio.sleep(10)

    async def _run():
        task = asyncio.get_running_loop().create_task(_body())
        if outcome == "cancelled":
            await asyncio.sleep(0)
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return task

    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_run())
    finally:
        loop.close()


@pytest.mark.no_test_domain
class TestOnHealthServerDone:
    def test_callback_logs_exception(self, caplog):
        task = _finished_task("raises")

        with caplog.at_level(logging.WARNING, logger="protean.server.engine"):
            Engine._on_health_server_done(task)

        assert any("bind failed" in r.message for r in caplog.records)

    @pytest.mark.parametrize("outcome", ["cancelled", "succeeds"])
    def test_callback_ignores_a_task_that_did_not_fail(self, caplog, outcome):
        task = _finished_task(outcome)

        with caplog.at_level(logging.WARNING, logger="protean.server.engine"):
            Engine._on_health_server_done(task)

        assert not any("failed" in r.message for r in caplog.records)


class HealthUser(Aggregate):
    email: String()


class HealthUserRegistered(Event, part_of=HealthUser):
    user_id: Identifier()
    email: String()


class HealthUserHandler(EventHandler, part_of=HealthUser):
    @handle(HealthUserRegistered)
    def on_registered(self, event: HealthUserRegistered):
        pass


class HealthUserAuditHandler(EventHandler, part_of=HealthUser):
    @handle(HealthUserRegistered)
    def on_registered(self, event: HealthUserRegistered):
        pass


class HealthUserSubscriber(Subscriber):
    def __call__(self, data: dict) -> None:
        pass


# The collector names an event handler's row by the handler's registry key,
# and the engine keys its live subscription the same way.
HANDLER = fqn(HealthUserHandler)
AUDIT_HANDLER = fqn(HealthUserAuditHandler)

# A fixed instant for position writes, so ``lag_seconds`` is an exact number.
_POSITION_TIME = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _handler_domain(*handlers):
    """Return an initialised domain whose event handlers read the HealthUser stream."""
    domain = Domain(name="Test")
    domain.register(HealthUser)
    domain.register(HealthUserRegistered)
    for handler in handlers or (HealthUserHandler,):
        domain.register(handler)
    domain.init(traverse=False)
    return domain


def _write_events(domain, count):
    store = domain.event_store._adapter
    category = HealthUser.meta_.stream_category
    for n in range(count):
        store.write_message(
            f"{category}-1",
            "HealthUserRegistered",
            {"n": n},
            {"headers": {"id": str(uuid4()), "type": "HealthUserRegistered"}},
        )


def _set_lag(domain, lag, lag_seconds=0.0, handler=HealthUserHandler):
    """Leave *handler* *lag* events behind the stream head, *lag_seconds* old.

    Writes the handler's read position at ``head - lag``, stamped at a fixed
    instant, then sets the domain clock *lag_seconds* past that instant. The
    real collector then reports ``lag`` and, when ``lag > 0``, ``lag_seconds``.
    """
    store = domain.event_store._adapter
    category = HealthUser.meta_.stream_category
    head = domain.event_store.category_head_position(category)
    domain.clock = FrozenClock(_POSITION_TIME)
    store.write_message(
        f"position-{fqn(handler)}-{category}", "Read", {"position": head - lag}
    )
    domain.clock = FrozenClock(_POSITION_TIME + timedelta(seconds=lag_seconds))


def _breaker_subscription(engine, state):
    subscription = StreamSubscription(engine, "test::health_user", HealthUserHandler)
    subscription.circuit_state = state
    return subscription


def _subscription_without_breaker(engine):
    """Return a real event-store subscription, which carries no circuit breaker."""
    return EventStoreSubscription(engine, "test::health_user", HealthUserHandler)


def _status(name, **overrides):
    """Build a SubscriptionStatus with filler values for the fields the block does not read."""
    defaults = {
        "name": name,
        "handler_name": "OrderProjector",
        "subscription_type": "stream",
        "stream_category": "order",
        "lag": 0,
        "pending": 0,
        "current_position": "5",
        "head_position": "5",
        "status": "ok",
        "consumer_count": 1,
        "dlq_depth": 0,
    }
    defaults.update(overrides)
    return SubscriptionStatus(**defaults)


@pytest.mark.no_test_domain
class TestSubscriptionHealthBlock:
    """Run the real status collector on the memory event store, in the probe's worker thread.

    The collector enters its own ``domain_context()`` in that thread. Each test
    sets its context up on the event loop. A handler's lag is the stream
    head minus its stored read position, so the tests write events and a
    position to set it. The collection-failure test patches the collector out.
    """

    def _domain(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        return domain

    async def test_block_reports_lag_and_status_per_subscription(self):
        domain = _handler_domain(HealthUserHandler, HealthUserAuditHandler)
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                _write_events(domain, 10)
                _set_lag(domain, 7)
                _set_lag(domain, 0, handler=HealthUserAuditHandler)

                result = await _readiness(engine)

                details = result["checks"]["subscriptions"]["details"]
                assert len(details) == 2

                by_name = {d["name"]: d for d in details}
                assert by_name[HANDLER]["lag"] == 7
                assert by_name[HANDLER]["pending"] == 0
                assert by_name[HANDLER]["status"] == "lagging"
                assert by_name[HANDLER]["handler_name"] == "HealthUserHandler"
                assert by_name[HANDLER]["stream_category"] == "test::health_user"
                assert by_name[AUDIT_HANDLER]["lag"] == 0
                assert by_name[AUDIT_HANDLER]["status"] == "ok"
        finally:
            domain.close()

    async def test_lag_seconds_survives_position_field_strip(self):
        domain = _handler_domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                _write_events(domain, 5)
                _set_lag(domain, 5, lag_seconds=12.5)

                result = await _readiness(engine)

                detail = result["checks"]["subscriptions"]["details"][0]
                assert detail["status"] == "lagging"
                assert detail["lag_seconds"] == 12.5
                # ``lag_seconds`` is health data and stays. ``last_updated`` is a
                # read-position field, so the probe removes it.
                assert "last_updated" not in detail
                # The checkpoint/recovery streams are bookkeeping, not health, so the
                # readiness probe drops them too and its shape does not change.
                assert "position_stream" not in detail
                assert "recovery_checkpoint_stream" not in detail
                assert "failed_positions_stream" not in detail
        finally:
            domain.close()

    async def test_unknown_lag_is_reported_as_null_not_zero(self):
        domain = _handler_domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)

                # No event has been written, so the store has no head position.
                result = await _readiness(engine)

                detail = result["checks"]["subscriptions"]["details"][0]
                assert detail["lag"] is None
                assert detail["status"] == "unknown"
        finally:
            domain.close()

    async def test_breaker_with_no_matching_status_is_still_reported(self):
        # The engine keys a ``sequential_by`` process manager as
        # ``{name}-partitioned``. The status collector reports the same process
        # manager per stream category. Its breaker therefore matches no status entry.
        domain = _handler_domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                engine._subscriptions["OrderProcessManager-partitioned"] = (
                    _breaker_subscription(engine, CircuitBreakerState.OPEN)
                )

                result = await _readiness(engine)

                details = result["checks"]["subscriptions"]["details"]
                by_name = {d["name"]: d for d in details}

                assert "circuit_state" not in by_name[HANDLER]

                orphan = by_name["OrderProcessManager-partitioned"]
                assert orphan["circuit_state"] == "open"
                assert orphan["status"] == "unknown"
                # Nothing is known about this key, so every count is null. A 0 here
                # would read as "no backlog" rather than "no data".
                assert orphan["lag"] is None
                assert orphan["lag_seconds"] is None
                assert orphan["pending"] is None
                assert orphan["dlq_depth"] is None
        finally:
            domain.close()

    async def test_lagging_subscription_does_not_make_engine_unready(self):
        domain = _handler_domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                _write_events(domain, 50)
                _set_lag(domain, 50)

                result = await _readiness(engine)

                assert result["checks"]["subscriptions"]["details"][0]["lag"] == 50
                assert (
                    result["checks"]["subscriptions"]["details"][0]["status"]
                    == "lagging"
                )
                assert result["status"] == "ok"
        finally:
            domain.close()

    async def test_open_circuit_breaker_does_not_make_engine_unready(self):
        domain = _handler_domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                # The probe reads breaker state from the engine's live subscriptions.
                engine._subscriptions[HANDLER] = _breaker_subscription(
                    engine, CircuitBreakerState.OPEN
                )

                result = await _readiness(engine)

                detail = result["checks"]["subscriptions"]["details"][0]
                assert detail["name"] == HANDLER
                assert detail["circuit_state"] == "open"
                assert result["status"] == "ok"
        finally:
            domain.close()

    async def test_collection_failure_degrades_gracefully(self):
        domain = self._domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                # The collector turns every backend error into an "unknown" row, so
                # a real store cannot make it raise; the patch stands in for that.
                with patch(
                    "protean.server.health.collect_subscription_statuses",
                    side_effect=RuntimeError("redis is down"),
                ):
                    result = await _readiness(engine)

                block = result["checks"]["subscriptions"]
                assert result["status"] == "ok"
                assert block["collection_error"] is True
                assert block["details"] == []
        finally:
            domain.close()

    async def test_total_counts_every_subscription_kind(self):
        domain = self._domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                engine._subscriptions["a"] = _subscription_without_breaker(engine)
                engine._broker_subscriptions["b"] = BrokerSubscription(
                    engine,
                    domain.brokers["default"],
                    "health_user_events",
                    HealthUserSubscriber,
                )
                engine._outbox_processors["c"] = OutboxProcessor(
                    engine, "default", "default"
                )

                result = await _readiness(engine)

                assert result["checks"]["subscriptions"]["total"] == 3
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestSubscriptionBlockRefresher:
    def _blocking_collector(self, started, release):
        """Return a collector that calls *started*, then blocks until *release* is set."""

        def _collect(_domain):
            started()
            release.wait(timeout=10)
            return [_status("orders-handler", lag=1, status="lagging")]

        return _collect

    async def test_block_is_empty_until_the_first_refresh_lands(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            engine._subscriptions["a"] = _subscription_without_breaker(engine)
            refresher = _SubscriptionBlockRefresher(engine)

            block = refresher.block
            assert block["collection_pending"] is True
            assert block["details"] == []
            # The engine supplies ``total``, so it is correct before the first
            # collection.
            assert block["total"] == 1

    async def test_probing_never_collects(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            refresher = _SubscriptionBlockRefresher(engine)
            await refresher._refresh_once()

            with patch(
                "protean.server.health.collect_subscription_statuses"
            ) as collect:
                for _ in range(10):
                    await _check_readiness(engine, refresher.block)

            assert collect.call_count == 0

    async def test_a_hung_collection_cannot_delay_a_probe(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        collecting, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()

        def started():  # called on the collector's thread
            loop.call_soon_threadsafe(collecting.set)

        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = _SubscriptionBlockRefresher(engine, interval=0.01)

                with patch(
                    "protean.server.health.collect_subscription_statuses",
                    side_effect=self._blocking_collector(started, release),
                ):
                    # One refresh ends when it fails. The loop that ``start``
                    # runs would retry forever.
                    refresher._task = asyncio.create_task(refresher._refresh_once())
                    await wait_for_event(collecting, refresher._task)

                    before = time.monotonic()
                    result = await _check_readiness(engine, refresher.block)
                    elapsed = time.monotonic() - before

                    await refresher.stop()

                assert elapsed < 0.5
                assert result["status"] == "ok"
                assert result["checks"]["subscriptions"]["collection_pending"] is True
        finally:
            release.set()

    async def test_a_failed_refresh_keeps_the_previous_block(self):
        domain = _handler_domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = _SubscriptionBlockRefresher(engine)
                _write_events(domain, 3)
                _set_lag(domain, 3)

                await refresher._refresh_once()
                assert refresher.block["details"][0]["lag"] == 3

                # Every error inside the collection is already caught and reported
                # in the block, so only a patch can make the refresh itself raise.
                with patch(
                    "protean.server.health._snapshot_and_collect",
                    side_effect=RuntimeError("collection blew up"),
                ):
                    await refresher._refresh_once()

                assert refresher.block["details"][0]["lag"] == 3
        finally:
            domain.close()

    async def test_block_reports_its_age_once_refreshes_stop_landing(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        clock = [1000.0]
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            refresher = _SubscriptionBlockRefresher(
                engine, interval=2.0, clock=lambda: clock[0]
            )

            await refresher._refresh_once()

            # Within a few intervals, still considered current.
            clock[0] += 5.0
            assert "stale" not in refresher.block

            # Well past them, and the age is reported rather than implied.
            clock[0] += 40.0
            stale = refresher.block
            assert stale["stale"] is True
            assert stale["age_seconds"] == 45.0

    async def test_the_loop_keeps_refreshing(self):
        # The test waits for lag written after the first refresh, so its result
        # does not depend on elapsed time under load.
        domain = _handler_domain()

        def _lag():
            details = refresher.block["details"]
            return details[0]["lag"] if details else None

        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = _SubscriptionBlockRefresher(engine, interval=0.01)

                await refresher.start()
                try:
                    for _ in range(500):
                        if "collection_pending" not in refresher.block:
                            break
                        await asyncio.sleep(0.01)
                    # A completed refresh is adopted, so the block is real by now.
                    assert "collection_pending" not in refresher.block
                    assert _lag() is None

                    # Only a later refresh can see this lag.
                    _write_events(domain, 3)
                    _set_lag(domain, 3)
                    for _ in range(500):
                        if _lag() == 3:
                            break
                        await asyncio.sleep(0.01)
                finally:
                    await refresher.stop()

                assert _lag() == 3, (
                    "the refresher did not collect again; the loop is not repeating"
                )
        finally:
            domain.close()

    async def test_start_is_idempotent_and_stop_cancels(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            refresher = _SubscriptionBlockRefresher(engine, interval=0.01)

            await refresher.start()
            task = refresher._task
            await refresher.start()
            assert refresher._task is task

            # Let the loop actually run before cancelling it, otherwise
            # whether the loop body executed at all is a race.
            for _ in range(500):
                if refresher._block is not None:
                    break
                await asyncio.sleep(0.01)
            assert refresher._block is not None

            await refresher.stop()
            assert task.cancelled() or task.done()
            # Stopping twice must not raise.
            await refresher.stop()

    async def test_refresh_runs_off_the_event_loop(self):
        domain = _handler_domain()
        seen = []

        class _ThreadRecordingClock(FrozenClock):
            # The collector reads the domain clock once per event-store row,
            # on whichever thread runs the collection.
            def now(self):
                seen.append(threading.current_thread())
                return super().now()

        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = _SubscriptionBlockRefresher(engine)
                domain.clock = _ThreadRecordingClock(_POSITION_TIME)

                await refresher._refresh_once()
        finally:
            domain.close()

        assert refresher.block["details"][0]["name"] == HANDLER
        assert seen
        assert threading.current_thread() not in seen

    async def test_a_broken_engine_does_not_break_the_block(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            # ``_subscriptions`` is never None in normal use. The probe must still
            # answer when ``_subscriptions`` is None.
            engine._subscriptions = None

            refresher = _SubscriptionBlockRefresher(engine)
            assert refresher.block["total"] == 0

            # Reading the breaker states off the broken registry fails too,
            # and the block reports the error instead of raising.
            await refresher._refresh_once()
            block = refresher.block
            assert block["collection_error"] is True
            assert block["details"] == []

    def test_rejects_a_nonsensical_interval(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            with pytest.raises(ValueError, match="interval"):
                _SubscriptionBlockRefresher(engine, interval=0)


@pytest.mark.no_test_domain
class TestLagDrainRate:
    # The rate is the change in ``lag_seconds`` per second. The refresher
    # computes the rate. The refresher is the only component that holds a
    # sample window. The rate is negative while the backlog drains and positive
    # while the backlog grows. It stays null until the refresher holds two
    # samples. The collector computes ``lag_seconds`` as the domain clock minus
    # the time of the handler's last read position.

    def _domain(self):
        domain = _handler_domain()
        with domain.domain_context():
            _write_events(domain, 5)
        return domain

    def _refresher(self, engine, clock):
        # Injected clock so the sample times are exact and the slope is a known
        # number, not something that depends on wall-clock jitter.
        return _SubscriptionBlockRefresher(engine, interval=2.0, clock=lambda: clock[0])

    async def _refresh_with(self, refresher, domain, lag_seconds):
        """Refresh once with the handler 5 events and *lag_seconds* behind."""
        _set_lag(domain, 5, lag_seconds=lag_seconds)
        await refresher._refresh_once()

    def _rate(self, refresher):
        return refresher.block["details"][0]["lag_drain_rate"]

    async def test_draining_lag_yields_a_negative_rate(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                # One sample: a rate is meaningless, so it stays null.
                await self._refresh_with(refresher, domain, 20.0)
                assert self._rate(refresher) is None

                # Two samples 2s apart, 20 → 16: slope is -2.0 lag-seconds/second.
                clock[0] += 2.0
                await self._refresh_with(refresher, domain, 16.0)
                assert self._rate(refresher) == pytest.approx(-2.0)

                # A third on the same line holds the slope at -2.0.
                clock[0] += 2.0
                await self._refresh_with(refresher, domain, 12.0)
                assert self._rate(refresher) == pytest.approx(-2.0)
        finally:
            domain.close()

    async def test_steady_caught_up_lag_yields_a_zero_rate(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)
                _set_lag(domain, 0)

                rates = []
                for _ in range(4):
                    await refresher._refresh_once()
                    assert refresher.block["details"][0]["lag_seconds"] == 0.0
                    rates.append(self._rate(refresher))
                    clock[0] += 2.0

                # First is null (one sample); the rest are exactly zero, never a
                # fabricated non-zero rate.
                assert rates[0] is None
                for rate in rates[1:]:
                    assert rate == pytest.approx(0.0, abs=1e-9)
        finally:
            domain.close()

    async def test_rising_backlog_yields_a_positive_rate(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                await self._refresh_with(refresher, domain, 4.0)
                clock[0] += 2.0
                await self._refresh_with(refresher, domain, 8.0)
                clock[0] += 2.0
                await self._refresh_with(refresher, domain, 12.0)

                # 4 → 8 → 12 over 2s steps: +2.0 lag-seconds/second.
                assert self._rate(refresher) == pytest.approx(2.0)
        finally:
            domain.close()

    async def test_state_is_bounded_by_the_sample_window(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)
                _set_lag(domain, 5, lag_seconds=9.0)

                # Far more refreshes than the window can hold.
                for _ in range(100):
                    await refresher._refresh_once()
                    clock[0] += 2.0

                window = refresher._samples[HANDLER]
                assert window.maxlen == 30
                assert len(window) == 30
        finally:
            domain.close()

    async def test_unknown_lag_stays_null_and_records_no_sample(self):
        domain = _handler_domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                # No event has been written, so the lag cannot be measured.
                await refresher._refresh_once()
                clock[0] += 2.0
                await refresher._refresh_once()

                detail = refresher.block["details"][0]
                assert detail["status"] == "unknown"
                assert detail["lag_seconds"] is None
                assert detail["lag_drain_rate"] is None
                # A 0 sample would later read as a real drain rate, so the refresher
                # records no sample.
                assert HANDLER not in refresher._samples
        finally:
            domain.close()

    async def test_a_gap_in_readable_lag_restarts_the_window(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                await self._refresh_with(refresher, domain, 20.0)
                clock[0] += 2.0
                await self._refresh_with(refresher, domain, 20.0)
                assert self._rate(refresher) == 0.0

                # The store loses every event, so the lag goes unreadable.
                domain.event_store._adapter.clear()
                clock[0] += 2.0
                await refresher._refresh_once()
                assert refresher.block["details"][0]["lag_seconds"] is None
                assert self._rate(refresher) is None
                assert HANDLER not in refresher._samples

                # Readings return an hour later.  The first one has nothing to
                # compare against, so it reads null rather than a slope smeared
                # across the outage.
                _write_events(domain, 5)
                clock[0] += 3600.0
                await self._refresh_with(refresher, domain, 10.0)
                assert self._rate(refresher) is None

                clock[0] += 2.0
                await self._refresh_with(refresher, domain, 8.0)

                # The slope comes from the two post-gap readings only.
                assert self._rate(refresher) == pytest.approx(-1.0)
        finally:
            domain.close()

    async def test_a_row_without_a_name_gets_a_null_rate(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                # The refresher keys each sample window by row name, so a row with no
                # name gets no window.
                block = {"total": 1, "details": [{"lag_seconds": 9.0}]}
                refresher._annotate_lag_drain_rates(block)

                assert block["details"][0]["lag_drain_rate"] is None
                assert refresher._samples == {}
        finally:
            domain.close()

    async def test_zero_time_variance_yields_null_not_a_crash(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                await self._refresh_with(refresher, domain, 20.0)
                await self._refresh_with(refresher, domain, 16.0)

                # Two samples share one instant, so the slope is undefined, not 0.
                assert self._rate(refresher) is None
        finally:
            domain.close()

    async def test_a_dropped_subscription_is_pruned_from_the_window(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        clock = [1000.0]
        with domain.domain_context():
            engine = Engine(domain, test_mode=True)
            refresher = self._refresher(engine, clock)

            refresher._annotate_lag_drain_rates(
                {
                    "total": 2,
                    "details": [
                        {"name": "orders-handler", "lag_seconds": 9.0},
                        {"name": "audit-handler", "lag_seconds": 3.0},
                    ],
                }
            )
            assert "audit-handler" in refresher._samples

            clock[0] += 2.0
            refresher._annotate_lag_drain_rates(
                {
                    "total": 1,
                    "details": [{"name": "orders-handler", "lag_seconds": 7.0}],
                }
            )

            # Pruning stops the key set from growing as subscriptions come and go.
            assert "orders-handler" in refresher._samples
            assert "audit-handler" not in refresher._samples

    async def test_a_non_dict_row_is_skipped_instead_of_crashing(self):
        # Annotation runs outside the collector's guard, so an error on one row
        # would end the refresher.
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                block = {
                    "total": 2,
                    "details": [
                        "not-a-row",
                        MappingProxyType({"name": "frozen", "lag_seconds": 4.0}),
                        {"name": "orders-handler", "lag_seconds": 9.0},
                    ],
                }
                refresher._annotate_lag_drain_rates(block)

                assert block["details"][0] == "not-a-row"
                assert "lag_drain_rate" not in block["details"][1]
                # The good row is still annotated, and only it holds a window.
                assert block["details"][2]["lag_drain_rate"] is None
                assert set(refresher._samples) == {"orders-handler"}
        finally:
            domain.close()

    async def test_a_block_without_a_list_of_details_is_left_alone(self):
        domain = self._domain()
        clock = [1000.0]
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)

                missing = {"total": 0}
                refresher._annotate_lag_drain_rates(missing)
                assert missing == {"total": 0}

                not_a_list = {"total": 0, "details": "boom"}
                refresher._annotate_lag_drain_rates(not_a_list)
                assert not_a_list == {"total": 0, "details": "boom"}

                assert refresher._samples == {}
        finally:
            domain.close()

    async def test_rate_field_is_present_on_the_readiness_block(self):
        domain = self._domain()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                _set_lag(domain, 5, lag_seconds=9.0)

                result = await _readiness(engine)

                detail = result["checks"]["subscriptions"]["details"][0]
                assert detail["lag_seconds"] == 9.0
                assert "lag_drain_rate" in detail
                assert detail["lag_drain_rate"] is None
        finally:
            domain.close()

    async def test_no_otel_gauge_carries_the_rate(self):
        domain = self._domain()
        reader = InMemoryMetricReader()
        domain._otel_meter_provider = MeterProvider(metric_readers=[reader])
        domain._otel_init_attempted = True
        clock = [1000.0]
        _scrape_cache.clear()
        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                refresher = self._refresher(engine, clock)
                await self._refresh_with(refresher, domain, lag_seconds=9.0)
                clock[0] += 2.0
                await self._refresh_with(refresher, domain, lag_seconds=5.0)
                assert self._rate(refresher) == -2.0

                _register_infrastructure_gauges([domain])
                names = {
                    metric.name
                    for resource in reader.get_metrics_data().resource_metrics
                    for scope in resource.scope_metrics
                    for metric in scope.metrics
                }
        finally:
            _scrape_cache.clear()
            domain.close()

        assert {"protean.engine.up", "protean.subscription.lag_seconds"} <= names
        assert [name for name in names if "drain" in name] == []

    async def test_rate_is_not_a_subscription_status_field(self):
        # The CLI and Observatory read SubscriptionStatus. The rate belongs to the
        # health block only.
        assert "lag_drain_rate" not in _status("orders-handler").to_dict()


@pytest.mark.no_test_domain
class TestHandleConnectionErrors:
    def _make_mock_writer(self, **overrides):
        writer = MagicMock()
        writer.drain = AsyncMock()
        writer.close = MagicMock()
        writer.wait_closed = AsyncMock()
        for k, v in overrides.items():
            setattr(writer, k, v)
        return writer

    @staticmethod
    def _disconnect_records(caplog):
        return [
            r
            for r in caplog.records
            if r.name == "protean.server.health"
            and r.getMessage() == "Health probe client disconnected"
        ]

    @pytest.mark.parametrize(
        "error", [asyncio.TimeoutError, ConnectionResetError, BrokenPipeError]
    )
    def test_client_disconnect_is_logged_at_debug(self, health_server, caplog, error):
        _, hs, loop, _ = health_server
        writer = self._make_mock_writer()

        async def _test():
            mock_reader = MagicMock()
            mock_reader.read = AsyncMock(side_effect=error)
            await hs._handle_connection(mock_reader, writer)

        with caplog.at_level(logging.DEBUG, logger="protean.server.health"):
            loop.run_until_complete(_test())

        records = self._disconnect_records(caplog)
        assert len(records) == 1
        assert records[0].levelno == logging.DEBUG
        assert isinstance(records[0].exc_info[1], error)
        writer.write.assert_not_called()
        writer.close.assert_called_once()

    def test_answered_probe_logs_no_disconnect(self, health_server, caplog):
        _, _, loop, port = health_server

        with caplog.at_level(logging.DEBUG, logger="protean.server.health"):
            status, _ = _parse_http(_fetch_health(loop, port, path="/healthz"))

        assert "200 OK" in status
        assert self._disconnect_records(caplog) == []

    def test_writer_close_exception_is_suppressed(self, health_server):
        _, hs, loop, _ = health_server

        async def _test():
            mock_reader = MagicMock()
            mock_reader.read = AsyncMock(return_value=b"GET /healthz HTTP/1.1\r\n\r\n")
            writer = self._make_mock_writer(
                close=MagicMock(side_effect=OSError("already closed")),
            )
            await hs._handle_connection(mock_reader, writer)

        loop.run_until_complete(_test())

    def test_writer_close_other_error_propagates(self, health_server):
        _, hs, loop, _ = health_server

        async def _test():
            mock_reader = MagicMock()
            mock_reader.read = AsyncMock(return_value=b"GET /healthz HTTP/1.1\r\n\r\n")
            writer = self._make_mock_writer(
                close=MagicMock(side_effect=RuntimeError("bug in close")),
            )
            await hs._handle_connection(mock_reader, writer)

        with pytest.raises(RuntimeError, match="bug in close"):
            loop.run_until_complete(_test())

    def test_generic_exception_is_logged_and_answered_with_503(
        self, health_server, caplog
    ):
        _, hs, loop, _ = health_server
        writer = self._make_mock_writer()

        async def _test():
            mock_reader = MagicMock()
            mock_reader.read = AsyncMock(side_effect=ValueError("unexpected"))
            await hs._handle_connection(mock_reader, writer)

        with caplog.at_level(logging.DEBUG, logger="protean.server.health"):
            loop.run_until_complete(_test())

        assert any(
            "Health server connection error" in r.message
            and r.levelno == logging.WARNING
            for r in caplog.records
        )

        # An empty reply looks the same as a dead process, so the handler answers
        # even when building the response fails.
        written = b"".join(call.args[0] for call in writer.write.call_args_list)
        assert written, "handler closed the socket without writing a response"
        assert b"503 Service Unavailable" in written
        # `degraded`, not `unavailable`: the latter is the shutdown signal, and
        # a client must not read a handler bug as "this pod is draining".
        assert b'"degraded"' in written
        assert b'"unavailable"' not in written

    def test_a_503_that_cannot_be_sent_is_logged(self, health_server, caplog):
        _, hs, loop, _ = health_server
        writer = self._make_mock_writer(
            drain=AsyncMock(side_effect=ConnectionResetError("client gone"))
        )

        async def _test():
            mock_reader = MagicMock()
            mock_reader.read = AsyncMock(side_effect=ValueError("unexpected"))
            await hs._handle_connection(mock_reader, writer)

        with caplog.at_level(logging.DEBUG, logger="protean.server.health"):
            loop.run_until_complete(_test())

        assert (
            "Could not send the 503 health reply: ConnectionResetError('client gone')"
            in caplog.messages
        )
        writer.close.assert_called_once()
