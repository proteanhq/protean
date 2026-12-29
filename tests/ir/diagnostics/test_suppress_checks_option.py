from protean import Aggregate, Command, Domain, Event
from protean.fields import field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class Suppressed(
    Aggregate,
    suppress_checks=["AGGREGATE_WITHOUT_COMMAND_HANDLER"],
):
    name: str | None = field(max_length=50, default=None)


class Kept(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderPlaced(Event, part_of=Order, suppress_checks=["UNHANDLED_EVENT"]):
    name: str | None = None


class PlaceOrder(Command, part_of=Order, suppress_checks=["UNUSED_COMMAND"]):
    name: str


class OrderSuppressingUnknownCode(Aggregate, suppress_checks=["NONEXISTENT_CODE"]):
    name: str | None = field(max_length=50, default=None)


class OrderWithSuppressChecks(
    Aggregate, suppress_checks="AGGREGATE_WITHOUT_COMMAND_HANDLER"
):
    name: str | None = field(max_length=50, default=None)


class TestSuppressChecksOption:
    def test_aggregate_suppresses_its_own_code(self):
        domain = Domain(name="SuppressAgg", root_path=".")
        try:
            domain.register(Suppressed)

            domain.register(Kept)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" not in _codes_for(
                ir, "Suppressed"
            )
            assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in _codes_for(ir, "Kept")
        finally:
            domain.close()

    def test_event_suppression_via_registry_no_options_block(self):
        # An event has no ``options`` block in the IR, so its suppression
        # resolves from the registry.
        domain = Domain(name="SuppressEvent", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "UNHANDLED_EVENT" not in _codes_for(ir, "OrderPlaced")
        finally:
            domain.close()

    def test_command_inherits_suppress_checks(self):
        # A command takes ``suppress_checks`` from the option set it inherits
        # from ``BaseMessageType``. The filtered comprehension in ``command.py``
        # passes the option on.
        domain = Domain(name="SuppressCommand", root_path=".")
        try:
            domain.register(Order)

            domain.register(PlaceOrder)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "UNUSED_COMMAND" not in _codes_for(ir, "PlaceOrder")
        finally:
            domain.close()

    def test_unmatched_code_removes_nothing(self):
        domain = Domain(name="SuppressNoMatch", root_path=".")
        try:
            domain.register(OrderSuppressingUnknownCode)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in _codes_for(ir, "Order")
        finally:
            domain.close()

    def test_bare_string_is_normalised_to_single_code(self):
        """A bare string iterated by character would match no code and leave the finding in place."""
        domain = Domain(name="SuppressBareString", root_path=".")
        try:
            domain.register(OrderWithSuppressChecks)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" not in _codes_for(ir, "Order")
        finally:
            domain.close()
