"""Build a CustomerOrderSummary read model from Customer and Order events."""

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()
domain.config["event_processing"] = "sync"


class CustomerRegistered(Event, part_of="Customer"):
    """A customer registered."""

    customer_id: Identifier(required=True)
    name: String(required=True)
    email: String(required=True)


class OrderPlaced(Event, part_of="Order"):
    """A customer placed an order."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


class OrderCancelled(Event, part_of="Order"):
    """An order was cancelled and its amount refunded."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    refund_amount: Decimal(precision=19, scale=4, required=True)


class Customer(Aggregate):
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


class Order(Aggregate):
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


class CustomerOrderSummary(Projection):
    """A summary of one customer's orders."""

    customer_id: Identifier(identifier=True, required=True)
    customer_name: String(max_length=100, required=True)
    email: String(max_length=200)
    order_count: Integer(default=0)
    total_spent: Decimal(precision=19, scale=4, default=0)


class CustomerOrderSummaryProjector(
    Projector,
    projector_for=CustomerOrderSummary,
    aggregates=[Customer, Order],
):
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


domain.init()
