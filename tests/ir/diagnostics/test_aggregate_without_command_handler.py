from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import field
from protean.ir.builder import IRBuilder


class Widget(Aggregate):
    label: str | None = field(max_length=50, default=None)


class PlaceOrder(Command, part_of="Order"):
    customer_name: str


class Order(Aggregate):
    customer_name: str = field(max_length=100)


class OrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class TestAggregateWithoutCommandHandler:
    def test_aggregate_without_handler_detected(self):
        domain = Domain(name="NoHandlerFmt", root_path=".")
        try:
            domain.register(Widget)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diag = next(
                d
                for d in ir["diagnostics"]
                if d["code"] == "AGGREGATE_WITHOUT_COMMAND_HANDLER"
            )
            assert diag["level"] == "warning"
            assert "Widget" in diag["message"]
            assert "no command handler" in diag["message"]
            assert "Widget" in diag["element"]
        finally:
            domain.close()

    def test_no_warning_when_handler_exists(self):
        domain = Domain(name="WithHandlerTest", root_path=".")
        try:
            domain.register(PlaceOrder)

            domain.register(Order)

            domain.register(OrderHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" not in codes
        finally:
            domain.close()


class Tracked(Aggregate):
    """Registered ``abstract`` by the tests that read it."""

    created_by: str | None = field(max_length=50, default=None)


class Ticket(Tracked):
    title: str | None = field(max_length=100, default=None)


class OpenTicket(Command, part_of=Ticket):
    title: str


class TicketCommandHandler(CommandHandler, part_of=Ticket):
    @handle(OpenTicket)
    def open(self, command):
        pass


def _flagged_elements(diagnostics: list[dict]) -> list[str]:
    return [
        d["element"]
        for d in diagnostics
        if d["code"] == "AGGREGATE_WITHOUT_COMMAND_HANDLER"
    ]


class TestAbstractAggregateIsNotFlagged:
    """An abstract base aggregate is never instantiated, so it needs no handler."""

    def test_abstract_base_with_handled_subclass_is_not_flagged(self):
        domain = Domain(name="AbstractBaseHandled", root_path=".")
        try:
            domain.register(Tracked, abstract=True)
            domain.register(Ticket)
            domain.register(OpenTicket)
            domain.register(TicketCommandHandler)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            # The abstract base has its own cluster, so the rule sees it and must skip it.
            assert any(fqn.endswith(".Tracked") for fqn in ir["clusters"])

            flagged = _flagged_elements(ir["diagnostics"])
            assert not any(element.endswith(".Tracked") for element in flagged)
            assert not any(element.endswith(".Ticket") for element in flagged)
        finally:
            domain.close()

    def test_abstract_base_is_not_flagged_through_domain_check(self):
        domain = Domain(name="AbstractBaseCheck", root_path=".")
        try:
            domain.register(Tracked, abstract=True)
            domain.register(Ticket)
            domain.register(OpenTicket)
            domain.register(TicketCommandHandler)

            report = domain.check(traverse=False)

            assert report["errors"] == []
            assert _flagged_elements(report["diagnostics"]) == []
        finally:
            domain.close()

    def test_unhandled_concrete_subclass_is_flagged_but_not_its_abstract_base(self):
        domain = Domain(name="AbstractBaseUnhandled", root_path=".")
        try:
            domain.register(Tracked, abstract=True)
            domain.register(Ticket)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            flagged = _flagged_elements(ir["diagnostics"])
            assert flagged
            assert any(element.endswith(".Ticket") for element in flagged)
            assert not any(element.endswith(".Tracked") for element in flagged)
        finally:
            domain.close()
