from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _findings,
)


class Order(Aggregate):
    name = String(max_length=50)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)


class OrderSaga(ProcessManager, stream_categories=["order"]):
    order_id = Identifier()

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.order_id = event.order_id


class OrderCompleted(Event, part_of=Order):
    order_id = Identifier(identifier=True)


class OrderSagaWithOnCompleted(ProcessManager, stream_categories=["order"]):
    order_id = Identifier()

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.order_id = event.order_id

    @handle(OrderCompleted, correlate="order_id", end=True)
    def on_completed(self, event):
        pass


class TestProcessManagerUnclosed:
    def test_unclosed_pm_flagged(self):
        domain = Domain(name="UnclosedPM", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderSaga)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _findings(ir, "PROCESS_MANAGER_UNCLOSED")
            assert len(findings) > 0
            finding = findings[0]
            assert "OrderSaga" in finding["element"]
            assert finding["level"] == "info"
        finally:
            domain.close()

    def test_closed_pm_not_flagged(self):
        domain = Domain(name="ClosedPM", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderCompleted)

            domain.register(OrderSagaWithOnCompleted)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _findings(ir, "PROCESS_MANAGER_UNCLOSED") == []
        finally:
            domain.close()

    def test_handlerless_pm_not_flagged(self):
        """A process manager with no handlers has no flow to close.

        A finding would carry the misleading message "no ``end=True`` handler".
        """
        domain = Domain(name="HandlerlessPM", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderSaga)

            domain.init(traverse=False)

            # A live process manager keeps its registered handlers. Only materialized
            # IR holds a process manager with no handlers.
            OrderSaga._handlers = {}
            ir = IRBuilder(domain).build()

            assert _findings(ir, "PROCESS_MANAGER_UNCLOSED") == []
        finally:
            domain.close()
