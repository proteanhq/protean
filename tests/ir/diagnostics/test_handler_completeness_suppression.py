from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.fields import field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class ControlOrder(Aggregate):
    name: str | None = field(max_length=50, default=None)


class ControlOrderPlaced(Event, part_of=ControlOrder):
    order_id: str = field(identifier=True)


class ControlSaga(ProcessManager, stream_categories=["order"]):
    order_id: str | None = None

    @handle(ControlOrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.order_id = event.order_id


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)


class OrderSaga(
    ProcessManager,
    stream_categories=["order"],
    suppress_checks=["PROCESS_MANAGER_UNCLOSED"],
):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.order_id = event.order_id


class TestHandlerCompletenessSuppression:
    """PROCESS_MANAGER_UNCLOSED stands in for the handler completeness rules on the ``suppress_checks`` path."""

    def test_suppress_process_manager_unclosed(self):
        # The same process manager without ``suppress_checks`` is flagged, so the
        # rule still runs. The last assertion then tests only the suppression.
        control = Domain(name="ControlPM", root_path=".")
        try:
            control.register(ControlOrder)
            control.register(ControlOrderPlaced)
            control.register(ControlSaga)

            control.init(traverse=False)
            control_ir = IRBuilder(control).build()
            assert "PROCESS_MANAGER_UNCLOSED" in _codes_for(control_ir, "ControlSaga")
        finally:
            control.close()

        domain = Domain(name="SuppressPM", root_path=".")
        try:
            domain.register(Order)
            domain.register(OrderPlaced)
            domain.register(OrderSaga)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "PROCESS_MANAGER_UNCLOSED" not in _codes_for(ir, "OrderSaga")
        finally:
            domain.close()
