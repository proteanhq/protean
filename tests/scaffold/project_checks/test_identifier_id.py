"""Checks for a slice in a project from ``protean new``.

``tests/scaffold/test_slice_generator.py`` writes the slice into the project and
runs these checks there.
"""

from scaffolded.domain import scaffolded
from scaffolded.order.aggregate import Order
from scaffolded.order.commands import CreateOrder


def test_the_order_is_read_back_by_its_identifier_id() -> None:
    scaffolded.process(CreateOrder(id="order-1", name="a name"))

    assert scaffolded.repository_for(Order).get("order-1").name == "a name"


def test_the_identifier_id_reaches_the_raised_event() -> None:
    order = Order.create(id="order-1", name="a name")

    assert [(type(event).__name__, event.order_id) for event in order._events] == [
        ("OrderCreated", "order-1")
    ]
