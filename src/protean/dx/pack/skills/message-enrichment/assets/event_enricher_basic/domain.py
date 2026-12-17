"""Attach tenant and aggregate context to every event.

Usage:
    g.tenant_id = "acme"
    order.place()  # raises OrderPlaced; enricher merges tenant + aggregate_type
"""

from protean import Aggregate, Domain, Event, g
from protean.fields import Identifier, String

domain = Domain()


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    customer_id: Identifier(required=True)
    status: String(default="draft")

    def place(self):
        self.status = "placed"
        self.raise_(OrderPlaced(order_id=self.order_id, customer_id=self.customer_id))


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)


@domain.event_enricher
def add_event_context(event, aggregate):
    return {
        "tenant_id": getattr(g, "tenant_id", None),
        "aggregate_type": type(aggregate).__name__,
    }


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        g.tenant_id = "acme"
        order = Order(order_id="ORD-1", customer_id="CUST-1")
        order.place()
        print("event raised; tenant + aggregate_type merged into extensions")
