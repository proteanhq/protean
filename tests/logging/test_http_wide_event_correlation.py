"""IDs that link the HTTP wide event to the domain wide events of its request.

The tests read the formatted JSON that the handlers from ``domain.init()`` write.
``caplog`` would show each record before the handler filters change it.
"""

from __future__ import annotations

import io
import json
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields import auto, field
from protean.integrations.fastapi import DomainContextMiddleware
from protean.utils.globals import current_domain
from protean.utils.logging import bind_event_context

pytestmark = [pytest.mark.no_test_domain, pytest.mark.fastapi]

type Events = Callable[[str], list[dict[str, Any]]]


class Order(Aggregate):
    order_id: str = auto(identifier=True)

    def place(self) -> None:
        self.raise_(OrderPlaced(order_id=self.order_id))


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class TagOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class CancelOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        _place(command.order_id)

    @handle(TagOrder)
    def tag(self, command: TagOrder) -> None:
        bind_event_context(request_id="bound-in-handler")

    @handle(CancelOrder)
    def cancel(self, command: CancelOrder) -> None:
        raise RuntimeError("deliberate failure")


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


def _place(order_id: str) -> None:
    order = Order(order_id=order_id)
    order.place()
    current_domain.repository_for(Order).add(order)


@pytest.fixture
def domain() -> Iterator[Domain]:
    domain = Domain(
        root_path=str(Path(__file__).parent),
        name="HttpCorrelation",
        config={
            "command_processing": "sync",
            "event_processing": "sync",
            "logging": {"level": "INFO", "format": "json"},
        },
    )
    for element in (
        Order,
        OrderPlaced,
        PlaceOrder,
        TagOrder,
        CancelOrder,
        OrderCommandHandler,
        OrderEventHandler,
    ):
        domain.register(element)
    yield domain
    domain.close()


@pytest.fixture
def events(domain) -> Iterator[Events]:
    """Initialize the domain and return a reader for one logger's JSON output."""
    root = logging.getLogger()
    saved = (root.handlers[:], root.filters[:], root.level)
    # domain.init() configures logging only when the root logger has no handlers.
    root.handlers.clear()
    root.filters.clear()
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    with patch.dict(os.environ, {}, clear=True):
        domain.init(traverse=False)

    output = io.StringIO()
    assert root.handlers
    for handler in root.handlers:
        assert isinstance(handler, logging.StreamHandler)
        handler.setStream(output)

    def read(logger: str) -> list[dict[str, Any]]:
        lines = [json.loads(line) for line in output.getvalue().splitlines()]
        return [line for line in lines if line["logger"] == logger]

    yield read

    root.handlers[:], root.filters[:] = saved[0], saved[1]
    root.setLevel(saved[2])
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


@pytest.fixture
def client(domain, events) -> TestClient:
    app = FastAPI()
    app.add_middleware(
        DomainContextMiddleware,
        route_domain_map={"/orders": domain},
        exclude_paths=["/orders/excluded"],
    )

    @app.post("/orders")
    def place_order(correlation_id: str | None = None) -> None:
        current_domain.process(
            PlaceOrder(order_id="o-1"), correlation_id=correlation_id
        )

    @app.post("/orders/without-command")
    def place_without_command() -> None:
        _place("o-1")

    @app.post("/orders/two-chains")
    def two_chains() -> None:
        current_domain.process(PlaceOrder(order_id="o-1"), correlation_id="chain-1")
        current_domain.process(PlaceOrder(order_id="o-2"), correlation_id="chain-2")

    @app.post("/orders/bound-in-handler")
    def tag_order() -> None:
        current_domain.process(TagOrder(order_id="o-1"))

    @app.post("/orders/bound-in-endpoint")
    def bind_in_endpoint() -> None:
        bind_event_context(request_id="bound-in-endpoint")
        current_domain.process(PlaceOrder(order_id="o-1"))

    @app.post("/orders/cancel")
    def cancel_order() -> None:
        current_domain.process(CancelOrder(order_id="o-1"), correlation_id="explicit")

    @app.get("/orders/ping")
    def ping() -> None:
        pass

    @app.get("/orders/boom")
    def boom() -> None:
        raise RuntimeError("deliberate failure")

    @app.get("/orders/excluded")
    def excluded() -> None:
        raise RuntimeError("deliberate failure")

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Correlation-ID": "corr-1"},
        {"X-Request-ID": "req-1"},
        {"X-Correlation-ID": "corr-1", "X-Request-ID": "req-1"},
    ],
    ids=["no-headers", "correlation", "request", "both"],
)
def test_domain_wide_events_share_both_ids_with_the_http_event(client, events, headers):
    response = client.post("/orders", headers=headers)

    assert response.status_code == 200
    [http] = events("protean.access.http")
    assert http["correlation_id"] == response.headers["X-Correlation-ID"]
    assert http["request_id"] == response.headers["X-Request-ID"]
    if "X-Correlation-ID" in headers:
        assert http["correlation_id"] == "corr-1"

    domain_events = events("protean.access")
    assert sorted(e["kind"] for e in domain_events) == ["command", "event"]
    for event in domain_events:
        assert event["correlation_id"] == http["correlation_id"]
        assert event["request_id"] == http["request_id"]


def test_http_event_carries_the_correlation_id_passed_to_process(client, events):
    response = client.post(
        "/orders?correlation_id=explicit", headers={"X-Correlation-ID": "corr-1"}
    )

    assert response.headers["X-Correlation-ID"] == "explicit"
    [http] = events("protean.access.http")
    assert http["correlation_id"] == "explicit"
    assert {e["correlation_id"] for e in events("protean.access")} == {"explicit"}


def test_request_id_links_commands_with_different_correlation_ids(client, events):
    client.post("/orders/two-chains", headers={"X-Request-ID": "req-1"})

    [http] = events("protean.access.http")
    domain_events = events("protean.access")
    assert {e["correlation_id"] for e in domain_events} == {"chain-1", "chain-2"}
    assert {e["request_id"] for e in [http, *domain_events]} == {"req-1"}
    assert http["correlation_id"] == "chain-2"


def test_request_id_links_an_event_raised_without_a_command(client, events):
    response = client.post(
        "/orders/without-command", headers={"X-Correlation-ID": "corr-1"}
    )

    [http] = events("protean.access.http")
    assert http["correlation_id"] == "corr-1"
    [event] = events("protean.access")
    assert event["kind"] == "event"
    assert event["request_id"] == response.headers["X-Request-ID"]


def test_http_event_carries_the_correlation_id_when_no_command_runs(client, events):
    response = client.get("/orders/ping")

    [http] = events("protean.access.http")
    assert http["correlation_id"]
    assert http["correlation_id"] == response.headers["X-Correlation-ID"]
    assert http["causation_id"] == ""
    assert events("protean.access") == []


def test_http_event_of_a_failed_request_carries_the_correlation_id(client, events):
    client.get("/orders/boom", headers={"X-Correlation-ID": "corr-1"})

    [http] = events("protean.access.http")
    assert http["event"] == "access.http_failed"
    assert http["correlation_id"] == "corr-1"


def test_unhandled_error_log_carries_the_correlation_id(client, events):
    client.get("/orders/excluded", headers={"X-Correlation-ID": "corr-1"})

    assert events("protean.access.http") == []
    [error] = events("protean.integrations.fastapi.middleware")
    assert error["event"] == "Unhandled error in GET /orders/excluded"
    assert error["correlation_id"] == "corr-1"


def test_http_event_has_no_correlation_id_without_a_domain(client, events):
    client.get("/unmapped", headers={"X-Correlation-ID": "corr-1"})

    [http] = events("protean.access.http")
    assert http["correlation_id"] == ""


@pytest.mark.parametrize("source", ["bound-in-handler", "bound-in-endpoint"])
def test_a_request_id_the_app_binds_stays_on_the_domain_event(client, events, source):
    client.post(f"/orders/{source}", headers={"X-Request-ID": "req-1"})

    [http] = events("protean.access.http")
    assert http["request_id"] == "req-1"
    domain_events = events("protean.access")
    command = next(e for e in domain_events if e["kind"] == "command")
    assert command["request_id"] == source


def test_a_domain_wide_event_outside_a_request_has_no_request_id(domain, events):
    with domain.domain_context():
        current_domain.process(PlaceOrder(order_id="o-1"))

    domain_events = events("protean.access")
    assert len(domain_events) == 2
    assert all("request_id" not in e for e in domain_events)


def test_a_failed_handler_shares_both_ids_with_the_http_event(client, events):
    client.post("/orders/cancel", headers={"X-Request-ID": "req-1"})

    [http] = events("protean.access.http")
    [failed] = events("protean.access")
    assert failed["event"] == "access.handler_failed"
    assert (http["request_id"], http["correlation_id"]) == ("req-1", "explicit")
    assert (failed["request_id"], failed["correlation_id"]) == ("req-1", "explicit")


def test_a_slow_handler_event_carries_the_request_id(domain, client, events):
    domain.config["logging"]["slow_handler_threshold_ms"] = 0.000001

    client.post("/orders", headers={"X-Request-ID": "req-1"})

    slow = events("protean.perf")
    assert slow
    assert {e["request_id"] for e in slow} == {"req-1"}


@contextmanager
def _raw_values(logger_name: str, field: str) -> Iterator[list[Any]]:
    """Collect *field* of each record on the logger, as set by the logging call.

    A logging setup without Protean's filters and formatter reads these values. The
    root handlers' filters change the record later, so the values are kept here.
    """
    values: list[Any] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            values.append(getattr(record, field, None))

    logger = logging.getLogger(logger_name)
    capture = Capture()
    logger.addHandler(capture)
    try:
        yield values
    finally:
        logger.removeHandler(capture)


def test_the_raw_http_record_carries_the_id_in_the_response_header(client):
    with _raw_values("protean.access.http", "correlation_id") as values:
        client.post("/orders?correlation_id=explicit")

    assert values == ["explicit"]


@pytest.mark.parametrize("source", ["bound-in-handler", "bound-in-endpoint"])
def test_the_raw_domain_record_carries_a_request_id_the_app_binds(client, source):
    with _raw_values("protean.access", "request_id") as values:
        client.post(f"/orders/{source}")

    assert source in values
    assert None not in values
