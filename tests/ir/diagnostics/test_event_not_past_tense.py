from protean import Aggregate, Domain, Event
from protean.fields import field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _assert_naming_diagnostic_shape,
)


class OrderCreating(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderProcessing(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderCreated(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderCancelled(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderStatus(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderShipping(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderSyncing(Event, part_of="Order"):
    order_id: str = field(identifier=True)


class TestEventNotPastTense:
    def test_gerund_events_flagged(self):
        domain = Domain(name="EventNaming", root_path=".")
        try:
            domain.register(OrderCreating)

            domain.register(OrderProcessing)

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            findings = [
                d for d in ir["diagnostics"] if d["code"] == "EVENT_NOT_PAST_TENSE"
            ]
            assert len(findings) == 2
            flagged = {d["element"] for d in findings}
            assert any("OrderCreating" in f for f in flagged)
            assert any("OrderProcessing" in f for f in flagged)
            for diag in findings:
                _assert_naming_diagnostic_shape(diag)
        finally:
            domain.close()

    def test_past_tense_events_not_flagged(self):
        domain = Domain(name="EventNamingClean", root_path=".")
        try:
            domain.register(OrderPlaced)

            domain.register(OrderCreated)

            domain.register(OrderCancelled)

            domain.register(OrderStatus)

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            findings = [
                d for d in ir["diagnostics"] if d["code"] == "EVENT_NOT_PAST_TENSE"
            ]
            assert findings == []
        finally:
            domain.close()

    def test_framework_events_skipped(self):
        """No user chose the name of a generated event, so the rule skips ``OrderSyncing``.

        Only the ``auto_generated`` half of the guard shows in behaviour. A fact
        event is always named ``<Aggregate>FactEvent`` and never ends in ``-ing``,
        so no domain can trigger the ``is_fact_event`` half. Reverting the guard
        fails the ``OrderSyncing`` assertion.
        """
        domain = Domain(name="EventNamingFramework", root_path=".")
        try:
            domain.register(Order)
            domain.register(OrderShipping)
            domain._register_framework_element(
                OrderSyncing, internal=False, auto_generated=True
            )

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
        finally:
            domain.close()
        findings = [d for d in ir["diagnostics"] if d["code"] == "EVENT_NOT_PAST_TENSE"]
        flagged = {d["element"] for d in findings}
        assert any("OrderShipping" in f for f in flagged)
        assert not any("OrderSyncing" in f for f in flagged)
