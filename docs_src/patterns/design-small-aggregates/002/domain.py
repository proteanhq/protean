from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import auto, field

domain = Domain(name="SmallAggregatesSnapshot")


# --8<-- [start:snapshot]
class CustomerSnapshot(ValueObject):
    customer_id: str
    name: str
    email: str


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer: CustomerSnapshot | None = None  # Snapshot, not the live aggregate
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)
    status: str = "pending"
    total: float = 0.0


# --8<-- [end:snapshot]


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)


domain.init()
