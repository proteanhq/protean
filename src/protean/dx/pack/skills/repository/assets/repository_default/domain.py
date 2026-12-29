"""Store and load an Order through the repository that Protean generates.

Usage:
    repo = domain.repository_for(Order)
    repo.add(order)
    loaded = repo.get("ORD-001")
"""

from decimal import Decimal

from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


class Order(Aggregate):
    """A customer's request to buy products."""

    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="draft")

    def place(self, total_amount: Decimal):
        if self.status != "draft":
            raise ValueError("Only draft orders can be placed")
        self.total_amount = total_amount
        self.status = "placed"

    def cancel(self):
        if self.status == "cancelled":
            raise ValueError("Order is already cancelled")
        self.status = "cancelled"


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Order)

        order = Order(order_id="ORD-001", customer_id="CUST-123")
        repo.add(order)
        print(f"Persisted order: {order.order_id}, status={order.status}")

        loaded_order = repo.get("ORD-001")
        print(f"Loaded order: {loaded_order.order_id}, status={loaded_order.status}")

        loaded_order.place(total_amount=Decimal("99.99"))
        repo.add(loaded_order)
        print(f"Updated order: {loaded_order.order_id}, status={loaded_order.status}")
