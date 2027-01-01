from uuid import uuid4

import pytest

from protean import Aggregate, Domain, Event, ProcessManager
from protean.core.process_manager import _resolve_correlation_value
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ConfigurationError
from protean.server import Engine
from protean.testing import given
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

from .elements import (
    Order,
    OrderFulfillmentPM,
    OrderPlaced,
    Payment,
    PaymentConfirmed,
    PaymentFailed,
    ShipmentDelivered,
    Shipping,
)


class OrderNoteAdded(Event, part_of=Order):
    """A note on an order. The order fulfillment process manager has no handler for this event."""

    order_id: str | None = None
    note: str | None = None


class Parcel(Aggregate):
    label: str | None = None


class ParcelSent(Event, part_of=Parcel):
    parcel_id: str | None = None


class ParcelPM(ProcessManager, stream_categories=["unstarted::parcel"]):
    parcel_id: str | None = None

    @handle(ParcelSent, start=True, correlate="parcel_id")
    def on_sent(self, event: ParcelSent) -> None:
        self.parcel_id = event.parcel_id


# Registered only with a domain that never runs ``init()`` or ``check()``, so
# no transition event class is ever generated for ``CratePM``.
class Crate(Aggregate):
    label: str | None = None


class CrateSent(Event, part_of=Crate):
    crate_id: str | None = None


class CratePM(ProcessManager, stream_categories=["uninitialized::crate"]):
    crate_id: str | None = None

    @handle(CrateSent, start=True, correlate="crate_id")
    def on_sent(self, event: CrateSent) -> None:
        self.crate_id = event.crate_id


@pytest.fixture(autouse=True)
def register_elements(test_domain, request):
    if "no_test_domain" in request.keywords:
        return
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(Payment)
    test_domain.register(PaymentConfirmed)
    test_domain.register(PaymentFailed)
    test_domain.register(Shipping)
    test_domain.register(ShipmentDelivered)
    test_domain.register(OrderNoteAdded)
    test_domain.register(OrderFulfillmentPM)
    test_domain.init(traverse=False)


class TestResolveCorrelationValue:
    def test_string_correlate(self):
        event = OrderPlaced(order_id="ORD-123", customer_id="CUST-1", total=100.0)
        result = _resolve_correlation_value(event, "order_id")
        assert result == "ORD-123"

    def test_dict_correlate(self):
        event = OrderPlaced(order_id="ORD-456", customer_id="CUST-2", total=200.0)
        result = _resolve_correlation_value(event, {"my_field": "order_id"})
        assert result == "ORD-456"

    def test_dict_correlate_reads_the_event_field_when_the_event_has_both(self):
        event = OrderPlaced(order_id="ORD-456", customer_id="CUST-2", total=200.0)
        result = _resolve_correlation_value(event, {"customer_id": "order_id"})
        assert result == "ORD-456"

    def test_invalid_correlate_spec(self):
        event = OrderPlaced(order_id="ORD-789", customer_id="CUST-3", total=300.0)
        with pytest.raises(ConfigurationError):
            _resolve_correlation_value(event, 12345)


class TestStartEvent:
    def test_start_event_creates_new_pm_instance(self, test_domain):
        order_id = str(uuid4())
        event = OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)

        OrderFulfillmentPM._handle(event)

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1

    def test_start_event_sets_pm_fields(self, test_domain):
        order_id = str(uuid4())
        event = OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)

        OrderFulfillmentPM._handle(event)

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        transition = messages[0].to_domain_object()
        assert transition.state["order_id"] == order_id
        assert transition.state["status"] == "awaiting_payment"


class TestSubsequentEvents:
    def test_subsequent_event_loads_existing_pm(self, test_domain):
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )

        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id, amount=100.0)
        )

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2

    def test_subsequent_event_updates_pm_state(self, test_domain):
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id, amount=100.0)
        )

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        latest_transition = messages[-1].to_domain_object()
        assert latest_transition.state["status"] == "awaiting_shipment"
        assert latest_transition.state["payment_id"] is not None


class TestNonStartEventWithNoPM:
    def test_non_start_event_with_no_existing_pm_is_skipped(self, test_domain):
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id, amount=100.0)
        )

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 0


class TestUnhandledEvent:
    async def test_event_without_a_handler_records_no_transition(self, test_domain):
        order = Order(customer_id="CUST-1", total=100.0)
        order.raise_(OrderNoteAdded(order_id=str(order.id), note="Gift wrap"))
        with UnitOfWork():
            current_domain.repository_for(Order).add(order)
        message = test_domain.event_store.read(
            f"{Order.meta_.stream_category}-{order.id}"
        )[0]
        engine = Engine(domain=test_domain, test_mode=True)

        handled = await engine.handle_message(OrderFulfillmentPM, message)

        pm_stream = f"{OrderFulfillmentPM.meta_.stream_category}-{order.id}"
        assert handled is True
        assert test_domain.event_store.read(pm_stream) == []


class TestDispatchBeforeInit:
    @pytest.mark.no_test_domain
    def test_dispatch_after_check_without_init_raises_configuration_error(self):
        """``domain.check()`` wires a process manager's handlers and sets up no event store."""
        domain = Domain(name="Unstarted")
        try:
            domain.register(Parcel)
            domain.register(ParcelSent)
            domain.register(ParcelPM)
            domain.check(traverse=False)

            with domain.domain_context():
                with pytest.raises(ConfigurationError) as exc:
                    given(ParcelPM, ParcelSent(parcel_id="P-1"))
        finally:
            domain.close()

        assert str(exc.value) == "Event store is not configured"

    @pytest.mark.no_test_domain
    def test_transition_without_init_raises_configuration_error(self):
        """A PM has no transition event class until its domain runs ``init()``."""
        domain = Domain(name="Uninitialized")
        try:
            domain.register(Crate)
            domain.register(CrateSent)
            domain.register(CratePM)

            with domain.domain_context():
                pm = CratePM(crate_id="C-1")
                with pytest.raises(ConfigurationError) as exc:
                    CratePM._persist_transition(pm, "on_sent")
        finally:
            domain.close()

        assert str(exc.value) == (
            "Process Manager `CratePM` has no transition event class. "
            "Ensure domain.init() has been called."
        )


class TestFullLifecycle:
    def test_full_order_fulfillment_lifecycle(self, test_domain):
        order_id = str(uuid4())
        payment_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )

        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=payment_id, order_id=order_id, amount=100.0)
        )

        # The ShipmentDelivered handler calls mark_as_complete().
        OrderFulfillmentPM._handle(ShipmentDelivered(order_id=order_id))

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        assert len(messages) == 3

        final = messages[-1].to_domain_object()
        assert final.state["status"] == "completed"
        assert final.is_complete is True
