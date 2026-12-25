from protean import Aggregate, Entity, ValueObject
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=30, default=None)


class Order(Aggregate):
    customer_id: str | None = None
    status: str = "new"
    shipping: Address | None = None
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)
    price: float | None = None


class Customer(Aggregate, stream_category="customers"):
    name: str | None = field(max_length=50, default=None)


class Email(ValueObject, part_of=Customer):
    address: str | None = field(max_length=254, default=None)
