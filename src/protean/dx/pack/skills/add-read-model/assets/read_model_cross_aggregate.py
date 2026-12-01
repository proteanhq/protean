"""Build a CustomerOrderSummary read model from Customer and Order events."""

from protean import Domain
from protean.core.projector import on
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain(__name__)
domain.config["event_processing"] = "sync"


@domain.event(part_of="Customer")
class CustomerRegistered:
    """A customer registered."""

    customer_id: Identifier(required=True)
    name: String(required=True)
    email: String(required=True)


@domain.event(part_of="Order")
class OrderPlaced:
    """A customer placed an order."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Order")
class OrderCancelled:
    """An order was cancelled and its amount refunded."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    refund_amount: Decimal(precision=19, scale=4, required=True)


@domain.aggregate
class Customer:
    """A registered customer."""

    name: String(required=True, max_length=100)
    email: String(required=True, max_length=200)

    @classmethod
    def register(cls, name, email):
        customer = cls(name=name, email=email)
        customer.raise_(
            CustomerRegistered(
                customer_id=customer.id,
                name=customer.name,
                email=customer.email,
            )
        )
        return customer


@domain.aggregate
class Order:
    """An order a customer placed."""

    customer_id: Identifier(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)
    status: String(default="placed")

    @classmethod
    def place(cls, customer_id, total_amount):
        order = cls(customer_id=customer_id, total_amount=total_amount)
        order.raise_(
            OrderPlaced(
                order_id=order.id,
                customer_id=customer_id,
                total_amount=total_amount,
            )
        )
        return order

    def cancel(self):
        self.status = "cancelled"
        self.raise_(
            OrderCancelled(
                order_id=self.id,
                customer_id=self.customer_id,
                refund_amount=self.total_amount,
            )
        )


@domain.projection
class CustomerOrderSummary:
    """A customer's name, order count and total spend."""

    customer_id: Identifier(identifier=True, required=True)
    customer_name: String(max_length=100, required=True)
    email: String(max_length=200)
    order_count: Integer(default=0)
    total_spent: Decimal(precision=19, scale=4, default=0)


@domain.projector(
    projector_for=CustomerOrderSummary,
    aggregates=[Customer, Order],
)
class CustomerOrderSummaryProjector:
    """Writes CustomerOrderSummary records from Customer and Order events."""

    @on(CustomerRegistered)
    def on_customer_registered(self, event: CustomerRegistered):
        repo = domain.repository_for(CustomerOrderSummary)
        summary = CustomerOrderSummary(
            customer_id=event.customer_id,
            customer_name=event.name,
            email=event.email,
            order_count=0,
            total_spent=0.0,
        )
        repo.add(summary)

    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = domain.repository_for(CustomerOrderSummary)
        summary = repo.get(event.customer_id)
        summary.order_count += 1
        summary.total_spent += event.total_amount
        repo.add(summary)

    @on(OrderCancelled)
    def on_order_cancelled(self, event: OrderCancelled):
        repo = domain.repository_for(CustomerOrderSummary)
        summary = repo.get(event.customer_id)
        summary.order_count -= 1
        summary.total_spent -= event.refund_amount
        repo.add(summary)
