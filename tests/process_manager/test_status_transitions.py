"""A process manager enforces a field's transition map on assignment."""

from enum import Enum
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.exceptions import ValidationError
from protean.fields import Identifier, field
from protean.utils.mixins import handle


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"


class Order(BaseAggregate):
    customer_id: Identifier()


class OrderStarted(BaseEvent):
    order_id: Identifier()


class OrderPlaced(BaseEvent):
    order_id: Identifier()


class FulfillmentPM(BaseProcessManager):
    order_id: Identifier()
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
    )

    @handle(OrderStarted, start=True, correlate="order_id")
    def on_started(self, event: OrderStarted) -> None:
        self.order_id = event.order_id

    @handle(OrderPlaced, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        self.status = OrderStatus.PLACED


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderStarted, part_of=Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(FulfillmentPM, stream_categories=["test::order"])
    test_domain.init(traverse=False)


def _value(status: object) -> object:
    return status.value if isinstance(status, Enum) else status


def test_allowed_assignment_succeeds():
    pm = FulfillmentPM(order_id="1")
    pm.status = OrderStatus.PLACED
    assert _value(pm.status) == "PLACED"


def test_forbidden_assignment_raises_and_keeps_the_state():
    pm = FulfillmentPM(order_id="1")
    with pytest.raises(ValidationError) as exc:
        pm.status = OrderStatus.CONFIRMED

    assert exc.value.messages["status"] == [
        (
            "Invalid status transition from 'DRAFT' to 'CONFIRMED'. "
            "Allowed transitions: PLACED"
        )
    ]
    assert _value(pm.status) == "DRAFT"


def test_rebuild_from_transition_events_raises_nothing():
    order_id = str(uuid4())
    FulfillmentPM._handle(OrderStarted(order_id=order_id))
    FulfillmentPM._handle(OrderPlaced(order_id=order_id))

    pm = FulfillmentPM._load_or_create(order_id, is_start=False)
    assert pm is not None
    # The rebuild converts the stored value to the field's type, so it holds
    # the member and not the raw stored string.
    assert pm.status is OrderStatus.PLACED

    with pytest.raises(ValidationError):
        pm.status = OrderStatus.DRAFT
