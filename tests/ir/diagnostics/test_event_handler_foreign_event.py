from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto, field
from protean.ir.builder import IRBuilder
from protean.utils import fqn


class Order(Aggregate):
    total: float | None = None


class Fulfillment(Aggregate):
    status: str | None = field(max_length=20, default=None)


class OrderShipped(Event, part_of=Order):
    order_id: str


class FulfillmentHandler(EventHandler, part_of=Fulfillment):
    @handle(OrderShipped)
    def on_order_shipped(self, event):
        pass


class Payment(Aggregate):
    amount: float | None = None


class PaymentCaptured(Event, part_of=Payment):
    payment_id: str


class FulfillmentStarted(Event, part_of=Fulfillment):
    order_id: str


class FulfillmentHandlerWithOwnEvent(EventHandler, part_of=Fulfillment):
    @handle(OrderShipped)
    def on_order_shipped(self, event):
        pass

    @handle(PaymentCaptured)
    def on_payment_captured(self, event):
        pass

    @handle(FulfillmentStarted)
    def on_fulfillment_started(self, event):
        pass


class OrderView(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)


class OrderProjector(Projector, projector_for=OrderView, aggregates=[Order]):
    @handle(FulfillmentStarted)
    def on_fulfillment_started(self, event):
        pass


class FlowOrderPlaced(Event, part_of="FlowOrder"):
    order_id: str


class FlowPaymentConfirmed(Event, part_of="FlowPayment"):
    order_id: str
    payment_id: str


class FlowOrder(Aggregate):
    total: float = 0.0


class FlowPayment(Aggregate):
    amount: float = 0.0


class OrderFulfillmentFlow(
    ProcessManager,
    stream_categories=["flow_order", "flow_payment"],
):
    order_id: str | None = None

    @handle(FlowOrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event):
        pass

    @handle(FlowPaymentConfirmed, correlate="order_id", end=True)
    def on_payment_confirmed(self, event):
        pass


class ShipOrder(Command, part_of=Order):
    order_id: str


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(ShipOrder)
    def handle_ship_order(self, command):
        pass


class FulfillmentEventHandler(EventHandler, part_of=Fulfillment):
    @handle(OrderShipped)
    def on_order_shipped(self, event):
        pass


class FulfillmentHandlerWithSuppressChecks(
    EventHandler,
    part_of=Fulfillment,
    suppress_checks=["EVENT_HANDLER_FOREIGN_EVENT"],
):
    @handle(OrderShipped)
    def on_order_shipped(self, event):
        pass


class FulfillmentHandlerWithOnPaymentCaptured(EventHandler, part_of=Fulfillment):
    @handle(OrderShipped)
    def on_order_shipped(self, event):
        pass

    @handle(PaymentCaptured)
    def on_payment_captured(self, event):
        pass


class OtherAggregate(Aggregate):
    name: str | None = field(max_length=20, default=None)


class ExternalEvent(Event, part_of=OtherAggregate):
    other_id: str


class ExternalEventHandler(EventHandler, part_of=Order):
    @handle(ExternalEvent)
    def on_external(self, event):
        pass


class TestEventHandlerForeignEvent:
    def test_foreign_event_flagged(self):
        domain = Domain(name="FEBasic", root_path=".")
        try:
            domain.register(Order)

            domain.register(Fulfillment)

            domain.register(OrderShipped)

            domain.register(FulfillmentHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "EVENT_HANDLER_FOREIGN_EVENT"
            ]
            assert len(diags) == 1
            d = diags[0]
            assert d["element"] == fqn(FulfillmentHandler)
            assert d["level"] == "warning"
            assert d["category"] == "handler_completeness"
            assert d["rule"]["rationale"]
            assert d["rule"]["fix"]
            assert d["suggestion"] == d["rule"]["fix"]
            # The message names the handler's cluster after "part_of" and the event's
            # cluster after "owned by cluster", so a swap of the two fails here.
            assert "FulfillmentHandler (part_of Fulfillment)" in d["message"]
            assert "owned by cluster Order" in d["message"]
        finally:
            domain.close()

    def test_two_foreign_events_yield_two_findings(self):
        domain = Domain(name="FEMulti", root_path=".")
        try:
            domain.register(Order)

            domain.register(Payment)

            domain.register(Fulfillment)

            domain.register(OrderShipped)

            domain.register(PaymentCaptured)

            domain.register(FulfillmentStarted)

            domain.register(FulfillmentHandlerWithOwnEvent)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "EVENT_HANDLER_FOREIGN_EVENT"
            ]
            assert len(diags) == 2
            messages = " ".join(d["message"] for d in diags)
            assert "OrderShipped" in messages
            assert "PaymentCaptured" in messages
            assert "FulfillmentStarted" not in messages
        finally:
            domain.close()

    def test_projector_out_of_scope(self):
        """A projector may handle another cluster's event, so the rule reads ``event_handlers`` only.

        The projector here belongs to neither cluster and handles
        ``Fulfillment``'s event. A projector in the event's own cluster would
        pass even if the rule scanned projectors.
        """
        domain = Domain(name="FEProjector", root_path=".")
        try:
            domain.register(Order)

            domain.register(Fulfillment)

            domain.register(FulfillmentStarted)

            domain.register(OrderView)

            domain.register(OrderProjector)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "EVENT_HANDLER_FOREIGN_EVENT" not in codes
        finally:
            domain.close()

    def test_process_manager_out_of_scope(self):
        """A process manager may coordinate events from two clusters, so the rule never reads ``ir["flows"]``."""
        domain = Domain(name="FEPm", root_path=".")
        try:
            domain.register(FlowOrderPlaced)

            domain.register(FlowPaymentConfirmed)

            domain.register(FlowOrder)

            domain.register(FlowPayment)

            domain.register(OrderFulfillmentFlow)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "EVENT_HANDLER_FOREIGN_EVENT" not in codes
        finally:
            domain.close()

    def test_orphaned_event_type_not_flagged(self):
        """The handled event belongs to another domain, so no cluster here owns its ``__type__``.

        No other rule flags this shape either.
        """
        other_domain = Domain(name="FEOrphanSource", root_path=".")
        domain = Domain(name="FEOrphan", root_path=".")
        try:
            other_domain.register(OtherAggregate)
            other_domain.register(ExternalEvent)
            other_domain.init(traverse=False)

            domain.register(Order)
            domain.register(ExternalEventHandler)
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "EVENT_HANDLER_FOREIGN_EVENT" not in codes
        finally:
            domain.close()
            other_domain.close()

    def test_command_handler_never_flagged(self):
        """The rule reads ``event_handlers`` only, so a command handler never appears in its findings.

        ``_validate_command_handler_method`` rejects a command handler for another
        aggregate's command. Registration therefore cannot produce a
        ``COMMAND_HANDLER_CROSS_CLUSTER`` finding. The command handler here
        belongs to its own command's cluster.
        """
        domain = Domain(name="FEDisjoint", root_path=".")
        try:
            domain.register(Order)

            domain.register(Fulfillment)

            domain.register(ShipOrder)

            domain.register(OrderShipped)

            domain.register(OrderCommandHandler)

            domain.register(FulfillmentEventHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "EVENT_HANDLER_FOREIGN_EVENT"
            ]
            assert len(diags) == 1
            assert diags[0]["element"] == fqn(FulfillmentEventHandler)
            assert diags[0]["element"] != fqn(OrderCommandHandler)
        finally:
            domain.close()

    def test_event_without_type_is_skipped_from_ownership(self):
        """An event with no ``__type__`` has no owner to compare against.

        A real event always has a ``__type__``, so the test clears it on the
        built IR and runs the diagnostic again.
        """
        domain = Domain(name="FENoType", root_path=".")
        try:
            domain.register(Order)

            domain.register(Fulfillment)

            domain.register(OrderShipped)

            domain.register(FulfillmentHandler)

            domain.init(traverse=False)
            builder = IRBuilder(domain)
            ir = builder.build()

            assert any(
                d["code"] == "EVENT_HANDLER_FOREIGN_EVENT" for d in ir["diagnostics"]
            )

            for event in ir["clusters"][fqn(Order)]["events"].values():
                event["__type__"] = None

            builder._diagnostics = []
            builder._diagnose_event_handler_foreign_event(ir)

            codes = [d["code"] for d in builder._diagnostics]
            assert "EVENT_HANDLER_FOREIGN_EVENT" not in codes
        finally:
            domain.close()

    def test_suppress_checks_drops_finding(self):
        domain = Domain(name="FESuppress", root_path=".")
        try:
            domain.register(Order)

            domain.register(Fulfillment)

            domain.register(OrderShipped)

            domain.register(FulfillmentHandlerWithSuppressChecks)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "EVENT_HANDLER_FOREIGN_EVENT" not in codes
        finally:
            domain.close()

    def test_suppressions_allow_list_grandfathers_first(self):
        domain = Domain(name="FEAllowList", root_path=".")
        try:
            domain.register(Order)

            domain.register(Payment)

            domain.register(Fulfillment)

            domain.register(OrderShipped)

            domain.register(PaymentCaptured)

            domain.register(FulfillmentHandlerWithOnPaymentCaptured)

            domain.config["lint"] = {"suppressions": {"EVENT_HANDLER_FOREIGN_EVENT": 1}}
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "EVENT_HANDLER_FOREIGN_EVENT"
            ]
            assert len(diags) == 1
        finally:
            domain.close()
