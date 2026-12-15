from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields.simple import String
from protean.ir.builder import IRBuilder


class Order(Aggregate):
    name = String(max_length=100)


class CreateOrder(Command, part_of=Order):
    name = String(required=True)


class UpdateOrder(Command, part_of=Order):
    name = String(required=True)


class CancelOrder(Command, part_of=Order):
    name = String(required=True)


class OrderHandler(CommandHandler, part_of=Order):
    @handle(CreateOrder)
    def create(self, command):
        pass

    @handle(UpdateOrder)
    def update(self, command):
        pass

    @handle(CancelOrder)
    def cancel(self, command):
        pass


class OrderCreated(Event, part_of=Order):
    name = String(required=True)


class OrderUpdated(Event, part_of=Order):
    name = String(required=True)


class OrderCancelled(Event, part_of=Order):
    name = String(required=True)


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderCreated)
    def on_created(self, event):
        pass

    @handle(OrderUpdated)
    def on_updated(self, event):
        pass

    @handle(OrderCancelled)
    def on_cancelled(self, event):
        pass


class OrderHandlerWithoutCancel(CommandHandler, part_of=Order):
    @handle(CreateOrder)
    def create(self, command):
        pass


class TestHandlerTooBroad:
    def test_broad_command_handler_detected(self):
        domain = Domain(name="BroadHandlerTest", root_path=".")
        try:
            domain.config["lint"] = {"handler_breadth_limit": 2}

            domain.register(Order)

            domain.register(CreateOrder)

            domain.register(UpdateOrder)

            domain.register(CancelOrder)

            domain.register(OrderHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [d for d in ir["diagnostics"] if d["code"] == "HANDLER_TOO_BROAD"]
            assert len(diags) == 1
            assert diags[0]["level"] == "info"
            assert "OrderHandler" in diags[0]["message"]
            assert "3 message types" in diags[0]["message"]
        finally:
            domain.close()

    def test_broad_event_handler_detected(self):
        domain = Domain(name="BroadEventHandlerTest", root_path=".")
        try:
            domain.config["lint"] = {"handler_breadth_limit": 2}

            domain.register(Order)

            domain.register(OrderCreated)

            domain.register(OrderUpdated)

            domain.register(OrderCancelled)

            domain.register(OrderEventHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [d for d in ir["diagnostics"] if d["code"] == "HANDLER_TOO_BROAD"]
            assert any("OrderEventHandler" in d["message"] for d in diags)
            assert all(d["level"] == "info" for d in diags)
        finally:
            domain.close()

    def test_no_warning_when_under_limit(self):
        domain = Domain(name="NarrowHandlerTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(CreateOrder)

            domain.register(OrderHandlerWithoutCancel)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "HANDLER_TOO_BROAD" not in codes
        finally:
            domain.close()
