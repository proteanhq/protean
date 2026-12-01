"""Store and load an Order through the repository that Protean generates.

Usage:
    repo = domain.repository_for(Order)
    repo.add(order)
    loaded = repo.get("ORD-001")
"""

from decimal import Decimal as D

from protean import Domain
from protean.fields import Decimal, Identifier, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer's request to buy products."""

    order_id: Identifier(identifier=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4, default=0)
    status: String(default="draft")

    def place(self, total_amount: D):
        if self.status != "draft":
            raise ValueError("Only draft orders can be placed")
        self.total_amount = total_amount
        self.status = "placed"

    def cancel(self):
        if self.status == "cancelled":
            raise ValueError("Order is already cancelled")
        self.status = "cancelled"


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        repo = domain.repository_for(Order)

        order = Order(order_id="ORD-001", customer_id="CUST-123")
        repo.add(order)
        print(f"Persisted order: {order.order_id}, status={order.status}")

        loaded_order = repo.get("ORD-001")
        print(f"Loaded order: {loaded_order.order_id}, status={loaded_order.status}")

        loaded_order.place(total_amount=D("99.99"))
        repo.add(loaded_order)
        print(f"Updated order: {loaded_order.order_id}, status={loaded_order.status}")
