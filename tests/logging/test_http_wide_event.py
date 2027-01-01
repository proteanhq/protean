# test_access_log.py covers the protean.access wide events of the handlers.

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from protean import Aggregate, Command, CommandHandler, Domain
from protean.fields import auto, field
from protean.integrations.fastapi import DomainContextMiddleware
from protean.utils.globals import current_domain
from protean.utils.logging import (
    bind_event_context,
    http_access_logger,
    unbind_event_context,
)
from protean.utils.mixins import handle


class Order(Aggregate, fact_events=True):
    order_id: str = auto(identifier=True)
    customer_name: str


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    customer_name: str


class ShipOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        current_domain.repository_for(Order).add(
            Order(order_id=command.order_id, customer_name=command.customer_name)
        )

    @handle(ShipOrder)
    def ship(self, command: ShipOrder) -> None:
        # The tests need only a second command in the request, so the handler
        # does nothing.
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(PlaceOrder)
    test_domain.register(ShipOrder)
    test_domain.register(OrderCommandHandler)
    test_domain.init(traverse=False)


def _make_app(
    domain,
    *,
    exclude_paths: Iterable[str] | None = None,
    emit: bool | None = None,
) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        DomainContextMiddleware,
        route_domain_map={"/orders": domain, "/healthz": domain},
        exclude_paths=exclude_paths,
        emit_http_wide_event=emit,
    )

    @app.post("/orders")
    def create_order():
        order_id = str(uuid4())
        current_domain.process(
            PlaceOrder(order_id=order_id, customer_name="Alice"),
            asynchronous=False,
        )
        return {"order_id": order_id}

    @app.post("/orders/two-commands")
    def two_commands():
        order_id = str(uuid4())
        current_domain.process(
            PlaceOrder(order_id=order_id, customer_name="Bob"),
            asynchronous=False,
        )
        current_domain.process(
            ShipOrder(order_id=order_id),
            asynchronous=False,
        )
        return {"order_id": order_id}

    @app.get("/orders/boom")
    def boom():
        raise RuntimeError("deliberate failure")

    @app.get("/orders/teapot")
    def teapot():
        raise HTTPException(status_code=418, detail="I'm a teapot")

    @app.get("/orders/bind")
    def bind_endpoint():
        bind_event_context(user_id="u-123", tier="gold")
        return {"ok": True}

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    return app


@pytest.fixture
def app(test_domain) -> FastAPI:
    return _make_app(test_domain)


@pytest.fixture
def client(app) -> TestClient:
    # The default TestClient raises server errors. The tests need the 500
    # response to assert the wide event's status_code.
    return TestClient(app, raise_server_exceptions=False)


def _http_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.access.http"]


class TestHttpWideEventEmission:
    def test_http_request_emits_wide_event(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.getMessage() == "access.http_completed"
        assert record.levelno == logging.INFO
        assert record.http_method == "POST"
        assert record.http_path == "/orders"
        assert record.http_status == 200
        assert record.http_duration_ms > 0
        assert record.route_pattern == "/orders"
        assert record.route_name == "create_order"

    def test_http_5xx_emits_at_error_level(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/boom")
        assert response.status_code == 500
        # On an unhandled exception the middleware builds the 500 response
        # itself, so the request-scoped headers reach the client.
        assert response.headers["X-Request-ID"]
        assert response.headers["X-Correlation-ID"]

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.levelno == logging.ERROR
        assert record.getMessage() == "access.http_failed"
        assert record.http_status == 500
        assert record.error_type == "RuntimeError"
        assert record.error_message == "deliberate failure"
        assert record.exc_info is not None

    def test_http_4xx_emits_at_warning_level(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/teapot")
        assert response.status_code == 418

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.levelno == logging.WARNING
        assert record.http_status == 418
        assert record.getMessage() == "access.http_completed"


class TestIdHeaderSanitization:
    def test_oversized_request_id_truncated(self, client, caplog):
        huge = "r" * 500
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders", headers={"X-Request-ID": huge})
        assert response.status_code == 200

        # ``_ID_HEADER_MAX_CHARS`` caps an ID at 200 characters.
        assert len(response.headers["X-Request-ID"]) == 200
        assert response.headers["X-Request-ID"] == "r" * 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert len(records[0].request_id) == 200

    def test_oversized_correlation_id_truncated(self, client, caplog):
        huge = "c" * 500
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders", headers={"X-Correlation-ID": huge})
        assert response.status_code == 200

        assert len(response.headers["X-Correlation-ID"]) == 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert len(records[0].correlation_id) == 200

    def test_surrounding_whitespace_is_stripped_from_id(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders", headers={"X-Request-ID": "  req-1 \t"})
        assert response.status_code == 200

        assert response.headers["X-Request-ID"] == "req-1"
        assert _http_records(caplog)[0].request_id == "req-1"

    def test_whitespace_only_id_auto_generates(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post(
                "/orders",
                headers={"X-Request-ID": "   ", "X-Correlation-ID": "\t\n"},
            )
        assert response.status_code == 200

        auto_req = response.headers["X-Request-ID"]
        auto_corr = response.headers["X-Correlation-ID"]
        assert len(auto_req) == 32
        assert len(auto_corr) == 32
        assert auto_req != auto_corr


class TestUnhandledExceptionReturns500WithHeaders:
    """The 500 response keeps headers that Starlette's ServerErrorMiddleware drops."""

    def test_unhandled_exception_synthesises_500_with_request_id(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get(
                "/orders/boom",
                headers={"X-Request-ID": "trace-on-error"},
            )
        assert response.status_code == 500
        assert response.headers["X-Request-ID"] == "trace-on-error"
        # Body is the middleware's plain 500 fallback.
        assert response.text == "Internal Server Error"


class TestRequestIdPropagation:
    def test_request_id_header_propagated(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post(
                "/orders",
                headers={"X-Request-ID": "test-123"},
            )
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] == "test-123"

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].request_id == "test-123"

    def test_request_id_auto_generated(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders")
        assert response.status_code == 200

        auto_id = response.headers["X-Request-ID"]
        # The middleware generates the ID with ``uuid4().hex``, which has 32
        # characters.
        assert len(auto_id) == 32

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].request_id == auto_id

    def test_request_id_echoed_on_unmapped_route(self, test_domain, caplog):
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware,
            route_domain_map={"/orders": test_domain},
        )

        @app.get("/unmapped")
        def unmapped():
            return {"ok": True}

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/unmapped", headers={"X-Request-ID": "u-42"})

        assert response.status_code == 200
        assert response.headers["X-Request-ID"] == "u-42"

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].request_id == "u-42"
        assert records[0].http_path == "/unmapped"


class TestCorrelationAcrossLayers:
    def test_correlation_links_http_and_domain(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            response = client.post(
                "/orders",
                headers={"X-Correlation-ID": "corr-xyz"},
            )
        assert response.status_code == 200

        http_records = _http_records(caplog)
        domain_records = [r for r in caplog.records if r.name == "protean.access"]
        assert len(http_records) == 1
        assert len(domain_records) >= 1

        assert http_records[0].correlation_id == "corr-xyz"
        assert domain_records[0].correlation_id == "corr-xyz"


class TestBindEventContextInEndpoint:
    def test_bind_event_context_in_endpoint(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/bind")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.http_path == "/orders/bind"
        assert record.user_id == "u-123"
        assert record.tier == "gold"

    def test_bind_event_context_cannot_overwrite_framework_fields(
        self, test_domain, caplog
    ):
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware, route_domain_map={"/orders": test_domain}
        )

        @app.get("/orders/spoof")
        def spoof():
            bind_event_context(http_status=999, request_id="attacker", tier="gold")
            return {"ok": True}

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/spoof")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.http_status == 200
        assert record.request_id != "attacker"
        assert record.tier == "gold"


class TestExcludedPaths:
    def test_excluded_paths_no_wide_event(self, test_domain, caplog):
        app = _make_app(test_domain, exclude_paths=["/healthz"])
        client = TestClient(app)

        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/healthz")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert records == []

    def test_non_excluded_paths_still_emit(self, test_domain, caplog):
        app = _make_app(test_domain, exclude_paths=["/healthz"])
        client = TestClient(app)

        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders")
        assert response.status_code == 200

        assert len(_http_records(caplog)) == 1

    def test_emission_disabled_globally(self, test_domain, caplog):
        app = _make_app(test_domain, emit=False)
        client = TestClient(app)

        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders")
        assert response.status_code == 200

        assert _http_records(caplog) == []

    def test_unhandled_error_is_logged_when_emission_is_disabled(
        self, test_domain, caplog
    ):
        app = _make_app(test_domain, emit=False)
        client = TestClient(app, raise_server_exceptions=False)

        with caplog.at_level(
            logging.DEBUG, logger="protean.integrations.fastapi.middleware"
        ):
            response = client.get("/orders/boom")
        assert response.status_code == 500

        records = [
            r
            for r in caplog.records
            if r.name == "protean.integrations.fastapi.middleware"
            and r.getMessage() == "Unhandled error in GET /orders/boom"
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.ERROR
        assert records[0].exc_info is not None
        assert str(records[0].exc_info[1]) == "deliberate failure"

    def test_unhandled_error_is_not_logged_twice_when_emission_is_on(
        self, client, caplog
    ):
        with caplog.at_level(logging.DEBUG):
            response = client.get("/orders/boom")
        assert response.status_code == 500

        assert len(_http_records(caplog)) == 1
        assert not [
            r
            for r in caplog.records
            if r.name == "protean.integrations.fastapi.middleware"
        ]

    def test_unhandled_error_is_logged_when_emission_fails(
        self, client, caplog, monkeypatch
    ):
        def broken_error(*args, **kwargs):
            raise RuntimeError("access logger broke")

        monkeypatch.setattr(http_access_logger, "error", broken_error)

        with caplog.at_level(
            logging.DEBUG, logger="protean.integrations.fastapi.middleware"
        ):
            response = client.get("/orders/boom")
        assert response.status_code == 500

        records = [
            r
            for r in caplog.records
            if r.name == "protean.integrations.fastapi.middleware"
            and r.getMessage() == "Unhandled error in GET /orders/boom"
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.ERROR
        assert str(records[0].exc_info[1]) == "deliberate failure"

    def test_domain_config_exclude_paths_honoured(self, test_domain, caplog):
        test_domain.config["logging"]["http"]["exclude_paths"] = ["/healthz"]
        # The middleware gets no exclude_paths, so the domain config applies.
        app = _make_app(test_domain)
        client = TestClient(app)

        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/healthz")
        assert response.status_code == 200

        assert _http_records(caplog) == []

    def test_domain_config_enabled_flag_honoured(self, test_domain, caplog):
        test_domain.config["logging"]["http"]["enabled"] = False
        app = _make_app(test_domain)
        client = TestClient(app)

        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders")
        assert response.status_code == 200

        assert _http_records(caplog) == []


class TestCommandsDispatched:
    def test_commands_dispatched_tracked(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post("/orders/two-commands")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.commands_dispatched_count == 2
        assert set(record.commands_dispatched) == {
            PlaceOrder.__type__,
            ShipOrder.__type__,
        }

    def test_no_commands_dispatched_yields_empty_list(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/bind")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].commands_dispatched == []
        assert records[0].commands_dispatched_count == 0


class TestClientMetadata:
    def test_user_agent_truncated(self, client, caplog):
        huge_agent = "a" * 400
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post(
                "/orders",
                headers={"User-Agent": huge_agent},
            )
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert len(records[0].user_agent) == 256

    def test_client_ip_prefers_forwarded_for(self, client, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.post(
                "/orders",
                headers={"X-Forwarded-For": "203.0.113.42, 10.0.0.1"},
            )
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        # The first hop is the client. The later hops are trusted proxies.
        assert records[0].client_ip == "203.0.113.42"

    def test_client_ip_empty_when_no_forwarded_and_no_peer(self, test_domain, caplog):
        from starlette.datastructures import Headers
        from starlette.requests import Request

        # Some deployments, such as lifespan-bound handlers, leave ``client``
        # as None in the ASGI scope.
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/ping",
            "scheme": "http",
            "headers": Headers({}).raw,
            "client": None,
            "server": ("testserver", 80),
            "query_string": b"",
            "root_path": "",
        }
        bare_request = Request(scope)  # type: ignore[arg-type]

        caplog.set_level(logging.DEBUG, logger="protean.access.http")
        DomainContextMiddleware._emit_http_wide_event(
            request=bare_request,
            response=None,
            status_code=200,
            duration_ms=1.0,
            request_id="rid",
            correlation_id="cid",
            commands_dispatched=[],
            error_info=None,
            app_context={},
            config={
                "log_request_headers": False,
                "log_response_headers": False,
            },
        )

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].client_ip == ""


class TestHeaderLogging:
    def test_log_request_headers_opt_in(self, test_domain, caplog):
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware,
            route_domain_map={"/orders": test_domain},
            log_request_headers=True,
        )

        @app.get("/orders/echo")
        def echo():
            return {"ok": True}

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get(
                "/orders/echo",
                headers={"X-Custom": "abc"},
            )
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].http_request_headers.get("x-custom") == "abc"

    def test_log_response_headers_opt_in(self, test_domain, caplog):
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware,
            route_domain_map={"/orders": test_domain},
            log_response_headers=True,
        )

        @app.get("/orders/resp")
        def with_header():
            from fastapi.responses import JSONResponse

            return JSONResponse({"ok": True}, headers={"X-Custom-Out": "yes"})

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/resp")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].http_response_headers.get("x-custom-out") == "yes"


class TestExplicit5xxResponseEmitsAtError:
    def test_5xx_without_exception_emits_error(self, test_domain, caplog):
        from fastapi.responses import JSONResponse

        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware, route_domain_map={"/orders": test_domain}
        )

        @app.get("/orders/oops")
        def oops():
            return JSONResponse({"error": "bad"}, status_code=500)

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/oops")
        assert response.status_code == 500

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.levelno == logging.ERROR
        assert record.getMessage() == "access.http_failed"
        assert not hasattr(record, "error_type")


class TestEmissionFailureDoesNotCrash:
    def test_emission_failure_swallowed(self, test_domain, caplog):
        from unittest.mock import patch

        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware, route_domain_map={"/orders": test_domain}
        )

        @app.get("/orders/ok")
        def ok():
            return {"ok": True}

        client = TestClient(app)
        with patch(
            "protean.integrations.fastapi.middleware.http_access_logger.info",
            side_effect=RuntimeError("emission broke"),
        ):
            response = client.get("/orders/ok")

        assert response.status_code == 200
        assert response.json() == {"ok": True}


class TestBindOutsideDomainContext:
    def test_bind_event_context_no_middleware_is_safe(self):
        """Calling bind_event_context without middleware/context does not raise."""
        # Simply verify the extras-mirror path handles the absence of g gracefully.
        from protean.utils.logging import _http_wide_event_extras

        assert _http_wide_event_extras() is None

    @pytest.mark.parametrize("error", [AttributeError, RuntimeError])
    def test_extras_helper_returns_none_when_g_lookup_raises(self, error, monkeypatch):
        from protean.utils import logging as protean_logging

        class _BadProxy:
            def get(self, name):
                raise error("simulated proxy failure")

        monkeypatch.setattr(protean_logging, "g", _BadProxy())
        assert protean_logging._http_wide_event_extras() is None


class TestUnbindEventContext:
    def test_unbind_removes_field_from_wide_event(self, test_domain, caplog):
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware, route_domain_map={"/orders": test_domain}
        )

        @app.get("/orders/unbind")
        def unbind_endpoint():
            bind_event_context(tier="gold", user_id="u-1")
            unbind_event_context("tier")
            return {"ok": True}

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/orders/unbind")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        record = records[0]
        assert record.user_id == "u-1"
        assert not hasattr(record, "tier")


class TestResolverPathWideEvent:
    def test_resolver_path_emits_wide_event(self, test_domain, caplog):
        app = FastAPI()

        def resolver(path: str):
            return test_domain if path.startswith("/api") else None

        app.add_middleware(DomainContextMiddleware, resolver=resolver)

        @app.get("/api/ping")
        def ping():
            return {"pong": True}

        client = TestClient(app)
        with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
            response = client.get("/api/ping")
        assert response.status_code == 200

        records = _http_records(caplog)
        assert len(records) == 1
        assert records[0].http_path == "/api/ping"
        # The resolver maps the path to test_domain, so the request gets a
        # generated correlation_id.
        assert records[0].correlation_id != ""


# Every request runs longer than the first threshold and under the second.
ALWAYS_SLOW_MS = 0.000001
NEVER_SLOW_MS = 3_600_000


def _status_app(**middleware_options) -> FastAPI:
    app = FastAPI()
    app.add_middleware(DomainContextMiddleware, **middleware_options)

    @app.get("/orders/plain")
    def plain():
        return {"ok": True}

    @app.get("/orders/sleep")
    def sleep():
        time.sleep(0.01)
        return {"ok": True}

    @app.get("/orders/bound")
    def bound():
        bind_event_context(status="pending")
        return {"ok": True}

    @app.get("/orders/bound-unavailable")
    def bound_unavailable():
        bind_event_context(status="pending")
        raise HTTPException(status_code=503)

    @app.get("/orders/bound-raises")
    def bound_raises():
        bind_event_context(status="pending")
        raise RuntimeError("boom")

    return app


def _get_record(app: FastAPI, path: str, caplog) -> logging.LogRecord:
    with caplog.at_level(logging.DEBUG, logger="protean"):
        TestClient(app).get(path)
    [record] = _http_records(caplog)
    return record


class TestSlowRequestStatus:
    def test_zero_threshold_sets_no_status(self, test_domain, caplog):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = 0
        app = _status_app(route_domain_map={"/orders": test_domain})

        record = _get_record(app, "/orders/sleep", caplog)

        assert record.http_duration_ms > 0
        assert not hasattr(record, "status")

    @pytest.mark.parametrize(
        ("threshold", "path", "expected"),
        [
            (ALWAYS_SLOW_MS, "/orders/bound", "slow"),
            (NEVER_SLOW_MS, "/orders/bound", "pending"),
            (ALWAYS_SLOW_MS, "/orders/bound-unavailable", "pending"),
            (ALWAYS_SLOW_MS, "/orders/bound-raises", "pending"),
        ],
    )
    def test_slow_replaces_a_bound_status_only_on_a_slow_request_below_500(
        self, test_domain, caplog, threshold, path, expected
    ):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = threshold
        app = _status_app(route_domain_map={"/orders": test_domain})

        assert _get_record(app, path, caplog).status == expected

    def test_threshold_too_large_for_a_float_still_logs_the_event(
        self, test_domain, caplog
    ):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = 10**400
        app = _status_app(route_domain_map={"/orders": test_domain})

        record = _get_record(app, "/orders/plain", caplog)

        assert record.getMessage() == "access.http_completed"

    def test_slow_request_logs_nothing_on_the_perf_logger(self, test_domain, caplog):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = ALWAYS_SLOW_MS
        app = _status_app(route_domain_map={"/orders": test_domain})

        record = _get_record(app, "/orders/plain", caplog)

        assert record.status == "slow"
        assert [r for r in caplog.records if r.name.startswith("protean.perf")] == []

    def test_each_request_uses_the_threshold_of_its_own_domain(
        self, test_domain, caplog
    ):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = NEVER_SLOW_MS
        other = Domain(
            name="Other",
            config={"logging": {"slow_handler_threshold_ms": ALWAYS_SLOW_MS}},
        )
        other.init(traverse=False)
        app = _status_app(
            route_domain_map={"/orders/plain": other, "/orders": test_domain}
        )

        assert _get_record(app, "/orders/plain", caplog).status == "slow"
        caplog.clear()
        assert not hasattr(_get_record(app, "/orders/sleep", caplog), "status")
