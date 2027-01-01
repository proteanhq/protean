"""Fixture: a class that mypy analyses twice, because it uses names declared below it."""

from protean import Aggregate
from protean.fields import field


class Order(Aggregate):
    customer_id: CustomerId
    status: str = field(choices=["draft", "sent"], default="draft")
    refund: Refund | None = None


def use(order: Order, invoice_id: InvoiceId) -> None:
    reveal_type(order.id)  # R: str  # N: attr-defined
    reveal_type(order.customer_id)  # R: CustomerId
    reveal_type(order.status)  # R: Literal['draft'] | Literal['sent']
    Order(id="o1", customer_id="c1")  # N: call-arg
    Order(customer_id=invoice_id)  # P: arg-type
    Order(customer_id="c1", status="lost")  # P: arg-type


class Refund(Aggregate):
    reason: str = ""


type CustomerId = str
type InvoiceId = str
