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
    build_diagnostics_test_domain,
)
from tests.ir.elements import build_published_event_domain


class ItemCreated(Event, part_of="Item"):
    item_id = Identifier(identifier=True)


class CreateItem(Command, part_of="Item"):
    name = String(required=True)


class Item(Aggregate):
    name = String(max_length=50)


class ItemHandler(EventHandler, part_of=Item):
    @handle(ItemCreated)
    def on_created(self, event):
        pass


class ItemCommandHandler(CommandHandler, part_of=Item):
    @handle(CreateItem)
    def handle_create(self, command):
        pass


class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(identifier=True)


class Order(Aggregate, fact_events=True):
    customer_name = String(max_length=100, required=True)


class TestDiagnostics:
    def test_unhandled_event_diagnostic(self):
        domain = build_diagnostics_test_domain()
        ir = IRBuilder(domain).build()
        unhandled = [d for d in ir["diagnostics"] if d["code"] == "UNHANDLED_EVENT"]
        assert len(unhandled) == 2

    def test_diagnostic_format(self):
        domain = build_diagnostics_test_domain()
        ir = IRBuilder(domain).build()
        for diag in ir["diagnostics"]:
            assert "code" in diag
            assert "element" in diag
            assert "level" in diag
            assert "message" in diag

    def test_no_unhandled_when_all_handled(self):
        domain = Domain(name="NoWarn", root_path=".")
        try:
            domain.register(ItemCreated)

            domain.register(CreateItem)

            domain.register(Item)

            domain.register(ItemHandler)

            domain.register(ItemCommandHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            unhandled = [d for d in ir["diagnostics"] if d["code"] == "UNHANDLED_EVENT"]
            unused = [d for d in ir["diagnostics"] if d["code"] == "UNUSED_COMMAND"]
            assert len(unhandled) == 0
            assert len(unused) == 0
        finally:
            domain.close()

    def test_published_events_excluded_from_unhandled(self):
        """A published event is meant for consumers outside the domain, so the rule does not flag it."""
        domain = build_published_event_domain()
        ir = IRBuilder(domain).build()
        unhandled = [d for d in ir["diagnostics"] if d["code"] == "UNHANDLED_EVENT"]
        # The domain publishes AccountCreated and leaves AccountUpdated unpublished.
        unhandled_fqns = [d["element"] for d in unhandled]
        assert not any("AccountCreated" in f for f in unhandled_fqns)
        assert any("AccountUpdated" in f for f in unhandled_fqns)

    def test_fact_events_excluded_from_unhandled(self):
        domain = Domain(name="FactTest", root_path=".")
        try:
            domain.register(OrderPlaced)

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            unhandled = [d for d in ir["diagnostics"] if d["code"] == "UNHANDLED_EVENT"]
            unhandled_names = [d["element"] for d in unhandled]
            assert not any("OrderFactEvent" in n for n in unhandled_names)
            assert any("OrderPlaced" in n for n in unhandled_names)
        finally:
            domain.close()
