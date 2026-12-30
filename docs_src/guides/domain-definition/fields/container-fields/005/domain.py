from protean import Aggregate, Command, Domain, Entity, ValueObject

domain = Domain(name="Ordering")


# --8<-- [start:place_order]
from protean.fields import field


class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_id: str = field(max_length=50)
    quantity: int | None = field(min_value=1, default=None)


class OrderItemValueObject(ValueObject):
    id: str | None = None
    product_id: str = field(max_length=50)
    quantity: int | None = field(min_value=1, default=None)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemValueObject] = field(default_factory=list)


# --8<-- [end:place_order]

domain.init()
