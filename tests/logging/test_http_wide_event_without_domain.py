# The test_domain fixture keeps a domain context active, and the slow threshold
# then comes from that context. These requests need none active.

import itertools
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from protean import Domain
from protean.integrations.fastapi import DomainContextMiddleware
from protean.utils.logging import get_logging_config_value

pytestmark = pytest.mark.no_test_domain


def _record_of_request(
    caplog, path: str = "/unmapped", **middleware_options
) -> logging.LogRecord:
    app = FastAPI()
    app.add_middleware(DomainContextMiddleware, **middleware_options)

    @app.get("/{path:path}")
    def endpoint():
        return {"ok": True}

    with caplog.at_level(logging.DEBUG, logger="protean.access.http"):
        response = TestClient(app).get(path)

    assert response.status_code == 200
    [record] = [r for r in caplog.records if r.name == "protean.access.http"]
    return record


def _domain(threshold: float) -> Domain:
    domain = Domain(
        name="Shop", config={"logging": {"slow_handler_threshold_ms": threshold}}
    )
    domain.init(traverse=False)
    return domain


@pytest.fixture
def one_second_requests(monkeypatch):
    """Make each request take a second or more, past the built-in 500 ms threshold."""

    class _Clock:
        seconds = itertools.count()

        def perf_counter(self) -> float:
            return next(self.seconds)

    monkeypatch.setattr("protean.integrations.fastapi.middleware.time", _Clock())


def test_unmapped_request_is_slow_past_the_default_domains_threshold(caplog):
    record = _record_of_request(caplog, route_domain_map={"/orders": _domain(0.000001)})

    assert record.status == "slow"


def test_unmapped_request_has_no_status_when_the_default_domain_sets_zero(
    caplog, one_second_requests
):
    record = _record_of_request(caplog, route_domain_map={"/orders": _domain(0)})

    assert record.http_duration_ms > 500
    assert not hasattr(record, "status")


def test_resolver_without_a_domain_uses_the_built_in_threshold(
    caplog, one_second_requests
):
    record = _record_of_request(caplog, resolver=lambda path: None)

    assert record.http_duration_ms > 500
    assert record.status == "slow"


@pytest.mark.parametrize(
    ("short_prefix_ms", "long_prefix_ms", "slow"),
    [(3_600_000, 0.000001, True), (0.000001, 3_600_000, False)],
)
def test_unmapped_request_uses_the_threshold_of_the_longest_prefix(
    caplog, short_prefix_ms, long_prefix_ms, slow
):
    record = _record_of_request(
        caplog,
        route_domain_map={
            "/orders": _domain(short_prefix_ms),
            "/customers": _domain(long_prefix_ms),
        },
    )

    assert hasattr(record, "status") is slow


def test_unmapped_endpoint_does_not_read_the_default_domains_config():
    app = FastAPI()
    app.add_middleware(
        DomainContextMiddleware, route_domain_map={"/orders": _domain(7)}
    )

    @app.get("/unmapped")
    def unmapped():
        return {"threshold": get_logging_config_value("slow_handler_threshold_ms", 500)}

    assert TestClient(app).get("/unmapped").json() == {"threshold": 500}


@pytest.mark.parametrize(
    ("path", "slow"), [("/orders/plain", True), ("/orders", False)]
)
def test_mapped_request_uses_the_threshold_of_its_own_domain(
    caplog, one_second_requests, path, slow
):
    record = _record_of_request(
        caplog,
        path,
        route_domain_map={
            "/orders/plain": _domain(0.000001),
            "/orders": _domain(3_600_000),
        },
    )

    assert hasattr(record, "status") is slow
