"""Handle an Order's own OrderPlaced event in a handler that belongs to Order.

Usage:
    order = Order(order_id="ORD-001", customer_id="CUST-123", total_amount=99.99)
    order.place()
    domain.repository_for(Order).add(order)
    # OrderEventHandler automatically processes OrderPlaced event
"""

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import Decimal, Identifier, String

domain = Domain()
domain.config["event_processing"] = "sync"


class OrderPlaced(Event, part_of="Order"):
    """Raised when an order is placed."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


class Order(Aggregate):
    """A customer's order."""

    order_id: Identifier(identifier=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4)
    status: String(default="draft")
    confirmation_number: String()

    def place(self):
        if self.status != "draft":
            raise ValueError(f"Cannot place order in '{self.status}' status")
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total_amount=self.total_amount,
            )
        )


class OrderEventHandler(EventHandler, part_of=Order):
    """Gives each placed order a confirmation number."""

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = domain.repository_for(Order)
        order = repo.get(event.order_id)
        order.confirmation_number = f"CONF-{event.order_id}"
        repo.add(order)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(
            order_id="ORD-12345",
            customer_id="CUST-67890",
            total_amount=149.99,
        )
        order.place()
        domain.repository_for(Order).add(order)

        updated_order = domain.repository_for(Order).get("ORD-12345")
        print(
            f"Order {updated_order.order_id} confirmation: {updated_order.confirmation_number}"
        )
