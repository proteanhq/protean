from protean import Domain, handle
from protean.core.aggregate import BaseAggregate
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _findings,
)


class TestProjectorHandlesOrphanedEvent:
    def test_orphaned_event_flagged(self):
        domain = Domain(name="Orphan", root_path=".")

        @domain.aggregate
        class Order:
            name = String(max_length=50)

        @domain.event(part_of=Order)
        class OrderPlaced:
            order_id = Identifier(identifier=True)

        @domain.projection
        class OrderView:
            order_id = Identifier(identifier=True)

        @domain.projector(projector_for=OrderView, aggregates=[Order])
        class OrderViewProjector:
            @handle(OrderPlaced)
            def on_placed(self, event):
                pass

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

    def test_internal_aggregate_event_not_flagged(self):
        """The events of an ``internal`` aggregate are registered and dispatched.

        The aggregate itself stays out of clusters. The rule builds its set of registered types from every registered event,
        including events outside clusters.
        """
        domain = Domain(name="InternalEvt", root_path=".")

        @domain.aggregate
        class Order:
            name = String(max_length=50)

        class InternalTracker(BaseAggregate):
            name = String(max_length=50)

        @domain.event(part_of=InternalTracker)
        class TrackerFired:
            tracker_id = Identifier(identifier=True)

        domain.register(InternalTracker, internal=True)

        @domain.projection
        class OrderView:
            order_id = Identifier(identifier=True)

        @domain.projector(projector_for=OrderView, aggregates=[Order])
        class OrderViewProjector:
            @handle(TrackerFired)
            def on_tracker(self, event):
                pass

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _findings(ir, "PROJECTOR_HANDLES_ORPHANED_EVENT") == []

    def test_cross_aggregate_registered_event_not_flagged(self):
        """A projector may handle events from other aggregates, so the rule looks up registered types across all clusters."""
        domain = Domain(name="CrossAgg", root_path=".")

        @domain.aggregate
        class Order:
            name = String(max_length=50)

        @domain.aggregate
        class Payment:
            name = String(max_length=50)

        @domain.event(part_of=Payment)
        class PaymentReceived:
            payment_id = Identifier(identifier=True)

        @domain.projection
        class OrderView:
            order_id = Identifier(identifier=True)

        @domain.projector(projector_for=OrderView, aggregates=[Order])
        class OrderViewProjector:
            @handle(PaymentReceived)
            def on_payment(self, event):
                pass

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _findings(ir, "PROJECTOR_HANDLES_ORPHANED_EVENT") == []
