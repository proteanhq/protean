import logging

import pytest
from fastapi.testclient import TestClient

from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.profiles import SubscriptionType
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


@pytest.mark.fastapi
def test_health_router_serves_the_liveness_and_readiness_paths():
    example = load_example("guides/server/hardening/001/domain.py")

    client = TestClient(example.app)

    for path in ("/healthz", "/livez"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    readiness = client.get("/readyz")
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "ok"
    checks = readiness.json()["checks"]
    assert set(checks) == {"providers", "brokers", "caches", "event_store"}
    assert checks["providers"]["default"] == "ok"
    assert checks["event_store"] == "ok"
    assert client.get("/metrics").status_code == 404


def test_production_profile_resolves_to_a_stream_subscription_with_dlq():
    example = load_example("guides/server/hardening/003/domain.py")

    config = ConfigResolver(example.domain).resolve(example.OrderEventHandler)

    assert config.subscription_type == SubscriptionType.STREAM
    assert config.enable_dlq is True
    assert config.messages_per_tick == 100


def test_a_field_override_keeps_the_rest_of_the_profile():
    example = load_example("guides/server/hardening/003/domain.py")

    config = ConfigResolver(example.domain).resolve(example.BulkOrderHandler)

    assert config.messages_per_tick == 50
    assert config.subscription_type == SubscriptionType.STREAM
    assert config.enable_dlq is True
    assert config.blocking_timeout_ms == 5000


def test_closing_the_domain_runs_after_the_work(caplog):
    example = load_example("guides/server/hardening/004/domain.py")

    def work():
        logging.getLogger("tooling").info("work ran")

    example.do_the_work = work
    with caplog.at_level(logging.INFO):
        example.run_tool()

    messages = caplog.messages
    assert messages.index("work ran") < messages.index("Domain infrastructure closed")


def test_closing_the_domain_runs_when_the_work_fails(caplog):
    example = load_example("guides/server/hardening/004/domain.py")

    def failing_work():
        raise RuntimeError("tool failed")

    example.do_the_work = failing_work
    with caplog.at_level(logging.INFO, logger="protean.domain"):
        with pytest.raises(RuntimeError, match="tool failed"):
            example.run_tool()

    assert "Domain infrastructure closed" in caplog.messages
