from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto, field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _findings,
)


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)


class OrderView(Projection):
    order_id: str = auto(identifier=True)


class OrderViewProjector(
    Projector,
    projector_for=OrderView,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class InternalTracker(Aggregate):
    name: str | None = field(max_length=50, default=None)


class TrackerFired(Event, part_of=InternalTracker):
    tracker_id: str = field(identifier=True)


class OrderViewProjectorWithOnTracker(
    Projector,
    projector_for=OrderView,
    aggregates=[Order],
):
    @handle(TrackerFired)
    def on_tracker(self, event):
        pass


class Payment(Aggregate):
    name: str | None = field(max_length=50, default=None)


class PaymentReceived(Event, part_of=Payment):
    payment_id: str = field(identifier=True)


class OrderViewProjectorWithOnPayment(
    Projector,
    projector_for=OrderView,
    aggregates=[Order],
):
    @handle(PaymentReceived)
    def on_payment(self, event):
        pass


class TestProjectorHandlesOrphanedEvent:
    def test_orphaned_event_flagged(self):
        domain = Domain(name="Orphan", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderView)

            domain.register(OrderViewProjector)

            domain.init(traverse=False)

            # The ``@handle`` decorator requires a registered event class, so a live
            # domain cannot wire a projector to an unregistered event. After a rename
            # or a removal, an older or hand-edited source can still put a stale
            # ``__type__`` in materialized IR.
            method = next(iter(OrderViewProjector._handlers[OrderPlaced.__type__]))
            OrderViewProjector._handlers["Orphan.RemovedEvent.v1"] = {method}

            ir = IRBuilder(domain).build()

            findings = _findings(ir, "PROJECTOR_HANDLES_ORPHANED_EVENT")
            assert len(findings) > 0
            finding = findings[0]
            assert "OrderViewProjector" in finding["element"]
            assert finding["level"] == "warning"
            assert "RemovedEvent" in finding["message"]
            assert not any("OrderPlaced" in f["message"] for f in findings)
        finally:
            domain.close()

    def test_internal_aggregate_event_not_flagged(self):
        """The events of an ``internal`` aggregate are registered and dispatched.

        The aggregate itself stays out of clusters. The rule builds its set of registered types from every registered event,
        including events outside clusters.
        """
        domain = Domain(name="InternalEvt", root_path=".")
        try:
            domain.register(Order)

            domain.register(TrackerFired)

            domain._register_framework_element(
                InternalTracker, internal=True, auto_generated=False
            )

            domain.register(OrderView)

            domain.register(OrderViewProjectorWithOnTracker)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "PROJECTOR_HANDLES_ORPHANED_EVENT") == []
        finally:
            domain.close()

    def test_cross_aggregate_registered_event_not_flagged(self):
        """A projector may handle events from other aggregates, so the rule looks up registered types across all clusters."""
        domain = Domain(name="CrossAgg", root_path=".")
        try:
            domain.register(Order)

            domain.register(Payment)

            domain.register(PaymentReceived)

            domain.register(OrderView)

            domain.register(OrderViewProjectorWithOnPayment)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "PROJECTOR_HANDLES_ORPHANED_EVENT") == []
        finally:
            domain.close()
