"""Catch the domain errors that an application service's use cases raise.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        svc = OrderApplicationServices()
        try:
            order_id = svc.place_order(customer_id="CUST-001", items=[D("10.00"), D("20.00")])
        except ValidationError:
            ...  # Handle domain validation error
"""

from decimal import Decimal as D

from protean import Domain, current_domain, use_case
from protean.exceptions import ValidationError
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer's order, which needs at least one item to be placed."""

    customer_id: String(required=True)
    item_count: Integer(default=0)
    total_amount: Decimal(precision=19, scale=4, default=0)
    status: String(choices=["DRAFT", "PLACED", "CANCELLED"], default="DRAFT")

    @classmethod
    def place(cls, customer_id: str, items: list[D]):
        if not items:
            raise ValidationError({"items": ["Order must have at least one item"]})

        order = cls(
            customer_id=customer_id,
            item_count=len(items),
            total_amount=sum(items, D("0")),
        )
        order.status = "PLACED"
        return order

    def cancel(self):
        if self.status == "CANCELLED":
            raise ValidationError({"status": ["Order is already cancelled"]})
        self.status = "CANCELLED"


@domain.application_service(part_of=Order)
class OrderApplicationServices:
    """Use cases that place and cancel orders."""

    @use_case
    def place_order(self, customer_id: str, items: list[D]) -> Identifier:
        order = Order.place(customer_id=customer_id, items=items)
        current_domain.repository_for(Order).add(order)
        return order.id

    @use_case
    def cancel_order(self, order_id: Identifier) -> None:
        order = current_domain.repository_for(Order).get(order_id)
        order.cancel()
        current_domain.repository_for(Order).add(order)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        svc = OrderApplicationServices()

        order_id = svc.place_order(customer_id="CUST-001", items=[D("10.00"), D("20.00"), D("15.00")])
        print(f"Order placed: {order_id}")

        try:
            svc.place_order(customer_id="CUST-002", items=[])
        except ValidationError as exc:
            print(f"Validation error: {exc.messages}")

        svc.cancel_order(order_id=order_id)
        print("Order cancelled")

        try:
            svc.cancel_order(order_id=order_id)
        except ValidationError as exc:
            print(f"Cancel error: {exc.messages}")
