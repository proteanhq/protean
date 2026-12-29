"""A process manager advances through a re-entrant cascade under synchronous processing (ADR-0053).

Under ``event_processing = "sync"``, a handler can dispatch the next command
with ``current_domain.process(..., asynchronous=False)``. The process manager
then advances past step 1. Dispatch runs breadth-first. With re-entrant
dispatch, the domain processed the next event before it persisted the current
step's transition. ``_load_or_create`` then read an empty process manager
stream and skipped the step without an error.

``test_sync_dispatch_integration.py`` starts each step from a separate
top-level aggregate save. These tests start the cascade from inside one
handler, where the re-entrant dispatch happens.
"""

from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    ProcessManager,
    Projection,
    Projector,
)
from protean.core.projector import on
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Order(Aggregate):
    customer: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    customer: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None
    customer: str | None = None


class Reservation(Aggregate):
    order_id: str | None = None


class ReserveStock(Command, part_of=Reservation):
    order_id: str = field(identifier=True)


class StockReserved(Event, part_of=Reservation):
    order_id: str | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        order = Order(id=command.order_id, customer=command.customer)
        order.raise_(OrderPlaced(order_id=command.order_id, customer=command.customer))
        current_domain.repository_for(Order).add(order)


class ReservationCommandHandler(CommandHandler, part_of=Reservation):
    @handle(ReserveStock)
    def reserve(self, command: ReserveStock) -> None:
        reservation = Reservation(order_id=command.order_id)
        reservation.raise_(StockReserved(order_id=command.order_id))
        current_domain.repository_for(Reservation).add(reservation)


class FulfillmentSaga(
    ProcessManager, stream_categories=["test::order", "test::reservation"]
):
    order_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "reserving"
        # The command raises StockReserved synchronously from inside this
        # handler. This is the re-entrant shape under test.
        current_domain.process(
            ReserveStock(order_id=event.order_id), asynchronous=False
        )

    @handle(StockReserved, correlate="order_id")
    def on_reserved(self, event: StockReserved) -> None:
        self.status = "reserved"


class ExplodingSaga(
    ProcessManager, stream_categories=["test::order", "test::reservation"]
):
    """An order saga whose second step raises an error. A test checks that the error reaches the caller."""

    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        current_domain.process(
            ReserveStock(order_id=event.order_id), asynchronous=False
        )

    @handle(StockReserved, correlate="order_id")
    def on_reserved(self, event: StockReserved) -> None:
        raise ValidationError({"stock": ["boom"]})


class OrderView(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = None


class OrderViewProjector(
    Projector,
    projector_for=OrderView,
    aggregates=[Order, Reservation],
):
    """Create the order view on OrderPlaced and update it on StockReserved.

    The update's ``get()`` raises ObjectNotFoundError if the nested event's
    projector runs before the originating event's projector.
    """

    @on(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        current_domain.repository_for(OrderView).add(
            OrderView(order_id=event.order_id, status="placed")
        )

    @on(StockReserved)
    def on_reserved(self, event: StockReserved) -> None:
        view = current_domain.repository_for(OrderView).get(event.order_id)
        view.status = "reserved"
        current_domain.repository_for(OrderView).add(view)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(PlaceOrder)
    test_domain.register(OrderPlaced)
    test_domain.register(Reservation)
    test_domain.register(ReserveStock)
    test_domain.register(StockReserved)
    test_domain.register(OrderCommandHandler)
    test_domain.register(ReservationCommandHandler)
    test_domain.init(traverse=False)


def _register_saga(test_domain, saga_cls):
    """Register one saga and run ``init()`` again.

    Each test registers only the saga it needs, so only that saga's handlers
    run. The error test must not also run the happy-path saga.
    """
    test_domain.register(saga_cls)
    test_domain.init(traverse=False)


def _pm_transitions(test_domain, pm_cls, order_id):
    stream = f"{pm_cls.meta_.stream_category}-{order_id}"
    return test_domain.event_store.read(stream)


class TestReentrantCascade:
    def test_multi_step_saga_advances_past_step_one(self, test_domain):
        _register_saga(test_domain, FulfillmentSaga)
        order_id = str(uuid4())

        current_domain.process(
            PlaceOrder(order_id=order_id, customer="Ada"), asynchronous=False
        )

        transitions = _pm_transitions(test_domain, FulfillmentSaga, order_id)
        # Two transitions: on_placed (reserving) then on_reserved (reserved).
        assert len(transitions) == 2, [
            t.to_domain_object().state["status"] for t in transitions
        ]
        final = transitions[-1].to_domain_object()
        assert final.state["status"] == "reserved"

    def test_cascade_error_propagates_to_caller(self, test_domain):
        _register_saga(test_domain, ExplodingSaga)

        order_id = str(uuid4())
        with pytest.raises(Exception) as exc_info:
            current_domain.process(
                PlaceOrder(order_id=order_id, customer="Ada"), asynchronous=False
            )
        # The original ValidationError message survives the wrapping.
        assert "boom" in str(exc_info.value)

    def test_projector_create_before_update_ordering(self, test_domain):
        test_domain.register(OrderView)
        test_domain.register(OrderViewProjector)
        _register_saga(test_domain, FulfillmentSaga)

        order_id = str(uuid4())
        current_domain.process(
            PlaceOrder(order_id=order_id, customer="Ada"), asynchronous=False
        )

        view = current_domain.repository_for(OrderView).get(order_id)
        assert view.status == "reserved"
