# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class LineItem(Entity, part_of="Order"):
    description: str = field(max_length=200)
    quantity: int = field(min_value=1, default=1)
    unit_price: float | None = field(min_value=0, default=None)


class Order(Aggregate):
    customer_name: str = field(max_length=100)
    items: list["LineItem"] = field(default_factory=list)


# --8<-- [end:full]

domain.init()
