import re
import shutil
import sys

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.cli import app
from protean.fields import auto
from protean.server.observatory import Observatory, metrics
from tests.docs.support import DOCS, DOCS_SRC, load_example

pytestmark = [pytest.mark.no_test_domain, pytest.mark.fastapi]


@pytest.fixture
def client():
    example = load_example("guides/server/monitoring/001/domain.py")
    return TestClient(example.observatory.app)


def test_the_health_endpoint_reports_the_domains_it_watches(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["domains"] == ["Shop"]


def test_the_outbox_endpoint_counts_messages_per_domain(client):
    response = client.get("/api/outbox")

    assert response.status_code == 200
    assert response.json()["Shop"]["counts"]["pending"] == 0


@pytest.mark.parametrize(
    "path", ["/", "/api/streams", "/api/stats", "/api/subscriptions"]
)
def test_the_listed_endpoints_answer(client, path):
    assert client.get(path).status_code == 200


def test_the_metrics_endpoint_serves_prometheus_text(client):
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "# TYPE protean_broker_up gauge" in response.text
    assert "protean_broker_up 1" in response.text


def test_an_endpoint_the_page_does_not_list_is_not_found(client):
    assert client.get("/api/unknown").status_code == 404


def test_the_observatory_command_passes_localhost_and_its_port_to_the_server(
    tmp_path, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        Observatory, "run", lambda self, host, port: calls.append((host, port))
    )
    shutil.copy(
        DOCS_SRC / "guides/server/monitoring/001/domain.py", tmp_path / "my_app.py"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))

    try:
        result = CliRunner().invoke(
            app, ["observatory", "--domain=my_app", "--port=9123"]
        )
    finally:
        module = sys.modules.pop("my_app", None)
        if module is not None:
            module.domain.close()

    assert result.exit_code == 0, result.output
    assert calls == [("127.0.0.1", 9123)]


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str


class ReceiptHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def send_receipt(self, event: OrderPlaced) -> None:
        """Receive the event."""


class StockHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced) -> None:
        """Receive the event."""


def _fail_an_outbox_row(domain: Domain) -> None:
    order = Order(order_id="order-1")
    order.raise_(OrderPlaced(order_id="order-1"))
    domain.repository_for(Order).add(order)

    repo = domain._get_outbox_repo("default")
    [row] = repo.query.all().items
    row.start_processing("worker-1")
    row.mark_failed(ConnectionError("broker down"))
    repo.add(row)


@pytest.mark.parametrize(
    ("dead_lettered", "alerting"),
    [
        (True, [("ReceiptHandler", "1"), ("StockHandler", "1")]),
        (False, []),
    ],
)
def test_the_dead_letter_alert_fires_for_each_handler_of_a_dead_lettered_stream(
    monkeypatch, dead_lettered, alerting
):
    """A failed outbox row, which is in no dead-letter queue, raises no alert."""
    page = (DOCS / "guides" / "server" / "monitoring.md").read_text(encoding="utf-8")
    [(metric, excluded_type)] = re.findall(
        r'^ +expr: (\w+dlq\w*)\{type!="(\w+)"\} > 0$', page, re.MULTILINE
    )
    domain = Domain(
        name="Store",
        config={
            "outbox": {"enabled": True},
            "server": {"default_subscription_type": "stream"},
        },
    )
    domain.register(Order)
    domain.register(OrderPlaced)
    domain.register(ReceiptHandler)
    domain.register(StockHandler)
    domain.init(traverse=False)

    # The scrape cache is module-wide and still holds the previous test's scrape.
    monkeypatch.setattr(metrics, "_scrape_cache", metrics._ScrapeCache())
    try:
        with domain.domain_context():
            _fail_an_outbox_row(domain)
            if dead_lettered:
                domain.brokers["default"].publish("store::order:dlq", {"data": {}})
        text = TestClient(Observatory(domains=[domain]).app).get("/metrics").text
    finally:
        domain.close()

    samples = re.findall(
        rf'^{metric}{{.*handler="(\w+)",.*type="(\w+)"}} (\d+)$', text, re.MULTILINE
    )
    assert ("OutboxProcessor", "outbox", "1") in samples
    assert (
        sorted(
            (handler, depth)
            for handler, kind, depth in samples
            if kind != excluded_type and int(depth) > 0
        )
        == alerting
    )
