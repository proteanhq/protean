from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _findings,
)


class Order(Aggregate):
    name = String(max_length=50)


class Shipment(Aggregate):
    name = String(max_length=50)


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)


class DispatchShipment(Command, part_of=Shipment):
    shipment_id = Identifier(identifier=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class ShipmentDispatched(Event, part_of=Shipment):
    shipment_id = Identifier(identifier=True)


class OrderReactsToShipment(EventHandler, part_of=Order):
    @handle(ShipmentDispatched)
    def on_dispatched(self, event):
        pass


class TestCommandHandlerCrossCluster:
    def test_cross_cluster_command_flagged(self):
        domain = Domain(name="CrossCluster", root_path=".")
        try:
            domain.register(Order)

            domain.register(Shipment)

            domain.register(PlaceOrder)

            domain.register(DispatchShipment)

            domain.register(OrderCommandHandler)

            domain.init(traverse=False)

            # Handler setup requires the command and the handler to share part_of,
            # so registration rejects a handler for another cluster's command. An
            # older or hand-edited source can still put one in materialized IR. The
            # test adds the foreign command type to the handler map to reach it.
            method = next(iter(OrderCommandHandler._handlers[PlaceOrder.__type__]))
            OrderCommandHandler._handlers[DispatchShipment.__type__] = {method}

            ir = IRBuilder(domain).build()

            findings = _findings(ir, "COMMAND_HANDLER_CROSS_CLUSTER")
            assert len(findings) > 0
            finding = findings[0]
            assert "OrderCommandHandler" in finding["element"]
            assert finding["level"] == "warning"
            # The handler name and the command type already contain "Order" and
            # "Shipment", so the test checks for the FQN of each cluster.
            order_cluster = next(k for k in ir["clusters"] if k.endswith(".Order"))
            shipment_cluster = next(
                k for k in ir["clusters"] if k.endswith(".Shipment")
            )
            assert order_cluster != shipment_cluster
            assert order_cluster in finding["message"]
            assert shipment_cluster in finding["message"]
        finally:
            domain.close()

    def test_same_cluster_command_not_flagged(self):
        domain = Domain(name="SameCluster", root_path=".")
        try:
            domain.register(Order)

            domain.register(PlaceOrder)

            domain.register(OrderCommandHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "COMMAND_HANDLER_CROSS_CLUSTER") == []
        finally:
            domain.close()

    def test_unregistered_command_type_skipped(self):
        domain = Domain(name="UnregisteredCmd", root_path=".")
        try:
            domain.register(Order)

            domain.register(PlaceOrder)

            domain.register(OrderCommandHandler)

            domain.init(traverse=False)

            # No cluster registers this command type, so it has no owner.
            method = next(iter(OrderCommandHandler._handlers[PlaceOrder.__type__]))
            OrderCommandHandler._handlers["Ghost.Unknown.v1"] = {method}

            ir = IRBuilder(domain).build()

            assert _findings(ir, "COMMAND_HANDLER_CROSS_CLUSTER") == []
        finally:
            domain.close()

    def test_cross_cluster_event_handler_not_flagged(self):
        # An event handler may handle another cluster's event, so the rule
        # checks command handlers only.
        domain = Domain(name="EventCross", root_path=".")
        try:
            domain.register(Order)

            domain.register(Shipment)

            domain.register(ShipmentDispatched)

            domain.register(OrderReactsToShipment)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "COMMAND_HANDLER_CROSS_CLUSTER") == []
        finally:
            domain.close()
