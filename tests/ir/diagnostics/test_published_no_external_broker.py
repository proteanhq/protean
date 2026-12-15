from protean import Aggregate, Domain, Event
from protean.fields import Identifier
from protean.fields.simple import String
from protean.ir.builder import IRBuilder


class Order(Aggregate):
    name = String(max_length=100)


class OrderShipped(Event, part_of=Order, published=True):
    order_id = Identifier(required=True)


class TestPublishedNoExternalBroker:
    def test_published_event_without_broker_flagged(self):
        domain = Domain(name="PubNoBrokerTest", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderShipped)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "PUBLISHED_NO_EXTERNAL_BROKER"
            ]
            assert len(diags) == 1
            assert diags[0]["level"] == "warning"
        finally:
            domain.close()

    def test_no_warning_when_external_broker_configured(self):
        domain = Domain(name="PubWithBrokerTest", root_path=".")
        try:
            domain.config["outbox"] = {"external_brokers": ["redis"]}

            domain.register(Order)

            domain.register(OrderShipped)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "PUBLISHED_NO_EXTERNAL_BROKER" not in codes
        finally:
            domain.close()
