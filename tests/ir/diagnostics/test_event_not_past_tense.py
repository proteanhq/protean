from protean import Domain
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _assert_naming_diagnostic_shape,
)


class TestEventNotPastTense:
    def test_gerund_events_flagged(self):
        domain = Domain(name="EventNaming", root_path=".")

        @domain.event(part_of="Order")
        class OrderCreating:
            order_id = Identifier(identifier=True)

        @domain.event(part_of="Order")
        class OrderProcessing:
            order_id = Identifier(identifier=True)

        @domain.aggregate
        class Order:
            name = String(max_length=50)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        findings = [d for d in ir["diagnostics"] if d["code"] == "EVENT_NOT_PAST_TENSE"]
        assert len(findings) == 2
        flagged = {d["element"] for d in findings}
        assert any("OrderCreating" in f for f in flagged)
        assert any("OrderProcessing" in f for f in flagged)
        for diag in findings:
            _assert_naming_diagnostic_shape(diag)

    def test_past_tense_events_not_flagged(self):
        domain = Domain(name="EventNamingClean", root_path=".")

        @domain.event(part_of="Order")
        class OrderPlaced:
            order_id = Identifier(identifier=True)

        @domain.event(part_of="Order")
        class OrderCreated:
            order_id = Identifier(identifier=True)

        @domain.event(part_of="Order")
        class OrderCancelled:
            order_id = Identifier(identifier=True)

        @domain.event(part_of="Order")
        class OrderStatus:
            order_id = Identifier(identifier=True)

        @domain.aggregate
        class Order:
            name = String(max_length=50)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        findings = [d for d in ir["diagnostics"] if d["code"] == "EVENT_NOT_PAST_TENSE"]
        assert findings == []

    def test_framework_events_skipped(self):
        """No user chose the name of a generated event, so the rule skips ``OrderSyncing``.

        Only the ``auto_generated`` half of the guard shows in behaviour. A fact
        event is always named ``<Aggregate>FactEvent`` and never ends in ``-ing``,
        so no domain can trigger the ``is_fact_event`` half. Reverting the guard
        fails the ``OrderSyncing`` assertion.
        """
        from protean.core.event import BaseEvent

        domain = Domain(name="EventNamingFramework", root_path=".")

        @domain.aggregate
        class Order:
            name = String(max_length=50)

        @domain.event(part_of="Order")
        class OrderShipping:
            order_id = Identifier(identifier=True)

        class OrderSyncing(BaseEvent):
            order_id = Identifier(identifier=True)

        domain.register(OrderSyncing, part_of="Order", auto_generated=True)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        findings = [d for d in ir["diagnostics"] if d["code"] == "EVENT_NOT_PAST_TENSE"]
        flagged = {d["element"] for d in findings}
        assert any("OrderShipping" in f for f in flagged)
        assert not any("OrderSyncing" in f for f in flagged)
