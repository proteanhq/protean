# --8<-- [start:aggregates]
from typing import Annotated

from protean import Aggregate, Domain, current_domain
from protean.fields import auto, field

domain = Domain(name="Sales")

type CustomerId = Annotated[str, field(max_length=36)]


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str


class Order(Aggregate):
    customer_id: CustomerId
    total: float = 0.0


# --8<-- [end:aggregates]


# --8<-- [start:load]
def customer_of(order: Order) -> Customer:
    return current_domain.repository_for(Customer).get(order.customer_id)


# --8<-- [end:load]

domain.init()
