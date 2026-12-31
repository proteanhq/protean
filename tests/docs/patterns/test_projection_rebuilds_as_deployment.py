import pytest

from protean import Engine
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

ORDERS = [
    ("Ada", 100.0, 8.0, 5.0),
    ("Grace", 40.0, 3.2, 0.0),
]


def _in_context(module):
    with module.domain.domain_context():
        yield module


@pytest.fixture
def before():
    yield from _in_context(
        load_example("patterns/projection-rebuilds-as-deployment/001/domain.py")
    )


def _place_orders(example):
    repo = example.domain.repository_for(example.Order)
    ids = []
    for name, subtotal, tax, shipping in ORDERS:
        order = example.Order(
            customer_name=name, subtotal=subtotal, tax=tax, shipping=shipping
        )
        order.place()
        repo.add(order)
        ids.append(order.order_id)
    Engine(example.domain, test_mode=True).run()
    return ids


def _rows(example, projection_cls):
    view = example.domain.view_for(projection_cls)
    return sorted(
        (row.to_dict() for row in view.query.all().items),
        key=lambda row: row["customer_name"],
    )


def test_original_projection_holds_only_the_total(before):
    _place_orders(before)

    rows = _rows(before, before.OrderSummary)
    assert [(r["customer_name"], r["total"]) for r in rows] == [
        ("Ada", 113.0),
        ("Grace", 43.2),
    ]
    assert "subtotal" not in rows[0]


def test_shipping_an_order_raises_an_event_with_its_id(before):
    order = before.Order(customer_name="Ada")
    order.ship()

    (event,) = order._events
    assert isinstance(event, before.OrderShipped)
    assert event.order_id == order.order_id
