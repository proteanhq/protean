"""A process manager reports a field's ``error_messages`` text and still loads a stored value."""

from uuid import uuid4

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.mixins import handle


class Order(Aggregate):
    customer_id: str | None = None


class OrderStarted(Event, part_of=Order):
    order_id: str | None = None


class OrderEmptied(Event, part_of=Order):
    order_id: str | None = None


class FulfillmentPM(ProcessManager, stream_categories=["test::order"]):
    order_id: str | None = None
    count: int = field(
        default=1,
        min_value=1,
        error_messages={"min_value": "Order at least {min_value}"},
    )

    @handle(OrderStarted, start=True, correlate="order_id")
    def on_started(self, event: OrderStarted) -> None:
        self.order_id = event.order_id

    @handle(OrderEmptied, correlate="order_id")
    def on_emptied(self, event: OrderEmptied) -> None:
        self.count = 0


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Order, OrderStarted, OrderEmptied, FulfillmentPM):
        test_domain.register(element)
    test_domain.init(traverse=False)


def test_construction_reports_the_text():
    with pytest.raises(ValidationError) as exc:
        FulfillmentPM(order_id="1", count=0)

    assert exc.value.messages == {"count": ["Order at least 1"]}


def test_handler_assignment_reports_the_text():
    order_id = str(uuid4())
    FulfillmentPM._handle(OrderStarted(order_id=order_id))

    with pytest.raises(ValidationError) as exc:
        FulfillmentPM._handle(OrderEmptied(order_id=order_id))

    assert exc.value.messages == {"count": ["Order at least 1"]}


def test_rebuild_keeps_a_stored_value_that_fails_the_check():
    order_id = str(uuid4())
    pm = FulfillmentPM._load_or_create(order_id, is_start=True)
    assert pm is not None
    pm.order_id = order_id
    # A value stored before the field declared ``min_value`` no longer passes it.
    vars(pm)["count"] = 0
    FulfillmentPM._persist_transition(pm, "on_started")

    loaded = FulfillmentPM._load_or_create(order_id, is_start=False)

    assert loaded is not None
    assert loaded.count == 0
