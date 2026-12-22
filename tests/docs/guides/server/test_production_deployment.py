import pytest
from fastapi.testclient import TestClient

from protean.server import Engine
from protean.server.health import HealthServer
from tests.docs.support import domain_from_config, load_example

pytestmark = pytest.mark.no_test_domain


@pytest.mark.fastapi
def test_api_app_serves_the_liveness_and_readiness_paths():
    example = load_example("guides/server/production-deployment/001/domain.py")

    client = TestClient(example.app)

    assert client.get("/livez").status_code == 200
    readiness = client.get("/readyz")
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "ok"
    checks = readiness.json()["checks"]
    assert set(checks) == {"providers", "brokers", "caches", "event_store"}
    assert checks["providers"]["default"] == "ok"
    assert checks["event_store"] == "ok"
    assert client.get("/startupz").status_code == 404


def test_health_server_binds_every_interface_for_container_probes(tmp_path):
    domain = domain_from_config(
        "guides/server/production-deployment/health.toml", tmp_path
    )
    domain.init(traverse=False)

    health = HealthServer(Engine(domain, test_mode=True))
    assert health.host == "0.0.0.0"
    # The keys the file leaves out keep their defaults.
    assert health.port == 8080
    assert health.enabled is True
