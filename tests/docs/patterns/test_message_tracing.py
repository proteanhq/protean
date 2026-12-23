import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from protean import Engine
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

ITEMS = [{"sku": "BOOK-1", "qty": 2}]


@pytest.fixture
def example():
    module = load_example("patterns/message-tracing/001/domain.py")
    with module.domain.domain_context():
        yield module


@pytest.fixture
def client(example):
    app = FastAPI()
    app.include_router(example.router)
    return TestClient(app)


def _order_messages(example, order_id):
    return example.domain.event_store.read(f"myapp::order-{order_id}")


def _place_through_api(client, correlation_id):
    response = client.post(
        "/orders",
        json={"customer_id": "cust-1", "items": ITEMS},
        headers={"X-Correlation-ID": correlation_id},
    )
    assert response.status_code == 201
    return response.json()["order_id"]


def test_endpoint_passes_the_callers_correlation_id_to_the_events(example, client):
    order_id = _place_through_api(client, "req-abc-123")

    messages = _order_messages(example, order_id)
    assert [m.metadata.headers.type for m in messages] == ["MyApp.OrderPlaced.v1"]
    assert messages[0].metadata.domain.correlation_id == "req-abc-123"


def test_endpoint_generates_a_correlation_id_when_the_header_is_missing(
    example, client
):
    response = client.post("/orders", json={"customer_id": "cust-1", "items": ITEMS})

    assert response.status_code == 201
    generated = response.json()["correlation_id"]
    assert len(generated) == 32
    (placed,) = _order_messages(example, response.json()["order_id"])
    assert placed.metadata.domain.correlation_id == generated


def test_the_event_handler_reserves_the_stock_of_a_placed_order(example, client):
    order_id = _place_through_api(client, "req-abc-123")

    Engine(example.domain, test_mode=True).run()

    messages = _order_messages(example, order_id)
    assert [m.metadata.headers.type for m in messages] == [
        "MyApp.OrderPlaced.v1",
        "MyApp.InventoryReserved.v1",
    ]
    assert {m.metadata.domain.correlation_id for m in messages} == {"req-abc-123"}
    order = example.domain.repository_for(example.Order).get(order_id)
    assert order.status == "RESERVED"


def _confirmations(example, order_id):
    return [
        m
        for m in _order_messages(example, order_id)
        if m.metadata.headers.type == "MyApp.PaymentConfirmed.v1"
    ]


def test_subscriber_forwards_the_source_correlation_id(example, client):
    order_id = _place_through_api(client, "req-abc-123")

    # A direct call has no broker message in context, so only the subscriber's
    # own forwarding can carry the id to the event.
    example.PaymentSubscriber()(
        {
            "data": {"order_id": order_id},
            "metadata": {"domain": {"correlation_id": "pay-777"}},
        }
    )

    (confirmed,) = _confirmations(example, order_id)
    assert confirmed.metadata.domain.correlation_id == "pay-777"


@pytest.mark.parametrize(
    "message",
    [
        {},
        {"metadata": {}},
        {"metadata": None},
        {"metadata": {"domain": None}},
        {"metadata": {"domain": {"correlation_id": ""}}},
    ],
)
def test_subscriber_starts_a_new_chain_without_domain_metadata(
    example, client, message
):
    order_id = _place_through_api(client, "req-abc-123")

    example.PaymentSubscriber()({**message, "data": {"order_id": order_id}})

    (confirmed,) = _confirmations(example, order_id)
    generated = confirmed.metadata.domain.correlation_id
    assert len(generated) == 32
    assert generated != "req-abc-123"


def test_engine_delivers_a_broker_message_to_the_subscriber(example, client):
    order_id = _place_through_api(client, "req-abc-123")
    example.domain.brokers["default"].publish(
        "payments",
        {
            "data": {"order_id": order_id},
            "metadata": {"domain": {"correlation_id": "pay-777"}},
        },
    )

    Engine(example.domain, test_mode=True).run()

    (confirmed,) = _confirmations(example, order_id)
    assert confirmed.metadata.domain.correlation_id == "pay-777"
