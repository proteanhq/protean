# --8<-- [start:aggregate]
import itertools

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")

_order_numbers = itertools.count(1)


def next_order_id() -> str:
    return f"A-{next(_order_numbers)}"


class Customer(Aggregate):
    email: str = field(identifier=True, max_length=254)
    name: str


class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=20, default_factory=next_order_id)
    total: float = 0.0


# --8<-- [end:aggregate]

domain.init()
