from protean import Aggregate, Domain, Entity, Index
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:entity]
class Order(Aggregate):
    customer_id: str | None = field(max_length=64, default=None)
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku: str | None = field(max_length=64, default=None)
    quantity: int | None = None


# --8<-- [end:entity]

domain.init()
