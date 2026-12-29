from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import auto, field

domain = Domain(name="SmallAggregatesValueObjects")


# --8<-- [start:value_objects]
class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3)


class ShippingAddress(ValueObject):
    street: str
    city: str
    state: str
    postal_code: str
    country: str


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)
    total: Money | None = None
    shipping_address: ShippingAddress | None = None  # Snapshot at order time


# --8<-- [end:value_objects]


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)


domain.init()
