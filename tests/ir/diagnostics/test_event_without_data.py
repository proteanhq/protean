from protean import Aggregate, Domain, Event
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder
from protean.utils import fqn


class Order(Aggregate):
    name = String(max_length=100)


class OrderNudged(Event, part_of=Order):
    pass


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)


class OrderWithFactEvents(Aggregate, fact_events=True):
    name = String(max_length=100)


class TestEventWithoutData:
    def test_empty_event_detected(self):
        domain = Domain(name="EmptyEventTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderNudged)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [d for d in ir["diagnostics"] if d["code"] == "EVENT_WITHOUT_DATA"]
            assert len(diags) == 1
            assert diags[0]["level"] == "info"
            assert "OrderNudged" in diags[0]["message"]
        finally:
            domain.close()

    def test_no_warning_when_event_has_fields(self):
        domain = Domain(name="FieldEventTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "EVENT_WITHOUT_DATA" not in codes
        finally:
            domain.close()

    def test_fact_events_excluded(self):
        domain = Domain(name="FactEventTest", root_path=".")
        try:
            domain.register(OrderWithFactEvents)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            order_cluster = ir["clusters"][fqn(OrderWithFactEvents)]
            fact_events = [
                e
                for e in order_cluster["events"].values()
                if e.get("is_fact_event", False)
            ]
            assert len(fact_events) > 0, "Expected at least one fact event"

            diags = [d for d in ir["diagnostics"] if d["code"] == "EVENT_WITHOUT_DATA"]
            assert len(diags) == 0
        finally:
            domain.close()
