from protean import Aggregate, Entity, ValueObject
from protean.fields import HasMany, Identifier, field
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=30, default=None)


class Order(Aggregate):
    customer_id = Identifier()
    status: str = "new"
    shipping = ValueObjectField(Address)
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)
    price: float | None = None


class Customer(Aggregate, stream_category="customers"):
    name: str | None = field(max_length=50, default=None)


class Email(ValueObject, part_of=Customer):
    address: str | None = field(max_length=254, default=None)
