"""A process manager refuses a frozen-field write after its build."""

from datetime import date
from enum import Enum
from uuid import uuid4

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.mixins import handle

FROZEN = ["is frozen and cannot be changed"]


class Order(Aggregate):
    customer_id: str | None = None


class OrderStarted(Event, part_of=Order):
    order_id: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class OrderRerouted(Event, part_of=Order):
    order_id: str | None = None


class OrderCancelled(Event, part_of=Order):
    order_id: str | None = None


class Stage(Enum):
    NEW = "NEW"
    SHIPPED = "SHIPPED"
    CANCELLED = "CANCELLED"


OPENED_ON = date(2026, 3, 14)


def opened_on() -> date:
    return OPENED_ON


class FulfillmentPM(ProcessManager, stream_categories=["test::order"]):
    order_id: str | None = None
    channel: str = field(default="web", frozen=True)
    note: str | None = field(default=None)
    opened: date = field(default_factory=opened_on, frozen=True)
    stage: Stage = field(
        default=Stage.NEW, transitions={Stage.NEW: [Stage.SHIPPED]}, frozen=True
    )

    @handle(OrderStarted, start=True, correlate="order_id")
    def on_started(self, event: OrderStarted) -> None:
        self.order_id = event.order_id

    @handle(OrderPlaced, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        self.note = "placed"

    @handle(OrderRerouted, correlate="order_id")
    def on_rerouted(self, event: OrderRerouted) -> None:
        self.channel = "store"

    @handle(OrderCancelled, correlate="order_id")
    def on_cancelled(self, event: OrderCancelled) -> None:
        self.stage = Stage.CANCELLED


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        OrderStarted,
        OrderPlaced,
        OrderRerouted,
        OrderCancelled,
        FulfillmentPM,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def test_start_handler_creates_it_with_the_frozen_default():
    order_id = str(uuid4())
    FulfillmentPM._handle(OrderStarted(order_id=order_id))

    pm = FulfillmentPM._load_or_create(order_id, is_start=False)
    assert pm is not None
    assert pm.channel == "web"


def test_new_instance_on_the_start_path_refuses_a_write():
    pm = FulfillmentPM._load_or_create(str(uuid4()), is_start=True)
    assert pm is not None
    assert pm.channel == "web"

    with pytest.raises(ValidationError) as exc:
        pm.channel = "store"

    assert exc.value.messages == {"channel": FROZEN}


def test_handler_write_after_the_build_raises():
    order_id = str(uuid4())
    FulfillmentPM._handle(OrderStarted(order_id=order_id))

    with pytest.raises(ValidationError) as exc:
        FulfillmentPM._handle(OrderRerouted(order_id=order_id))

    assert exc.value.messages == {"channel": FROZEN}


def test_rebuild_from_transition_events_holds_the_stored_value():
    order_id = str(uuid4())
    FulfillmentPM._handle(OrderStarted(order_id=order_id))
    FulfillmentPM._handle(OrderPlaced(order_id=order_id))

    pm = FulfillmentPM._load_or_create(order_id, is_start=False)
    assert pm is not None
    assert pm.channel == "web"
    assert pm.note == "placed"
    # The stored state is JSON, so only the rebuild's write turns the stored
    # string back into a ``date``.
    assert type(pm.opened) is date
    assert pm.opened == OPENED_ON

    with pytest.raises(ValidationError) as exc:
        pm.channel = "store"

    assert exc.value.messages == {"channel": FROZEN}


def test_frozen_runs_before_the_transition_check():
    order_id = str(uuid4())
    FulfillmentPM._handle(OrderStarted(order_id=order_id))

    with pytest.raises(ValidationError) as exc:
        FulfillmentPM._handle(OrderCancelled(order_id=order_id))

    assert exc.value.messages == {"stage": FROZEN}


def test_delete_raises_and_keeps_the_value():
    pm = FulfillmentPM(order_id="1", channel="api")

    with pytest.raises(ValidationError) as exc:
        del pm.channel

    assert exc.value.messages == {"channel": FROZEN}
    assert pm.channel == "api"


def test_constructor_build_refuses_a_write():
    pm = FulfillmentPM(order_id="1", channel="api")
    assert pm._initialized is True
    assert pm.channel == "api"

    with pytest.raises(ValidationError) as exc:
        pm.channel = "store"

    assert exc.value.messages == {"channel": FROZEN}
    assert pm.channel == "api"


def test_a_field_that_is_not_frozen_still_assigns():
    pm = FulfillmentPM(order_id="1")
    pm.note = "hello"
    assert pm.note == "hello"
