from protean import Aggregate, Entity, ValueObject
from protean.fields import Float, HasMany, Identifier, String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    street = String(max_length=50)
    city = String(max_length=30)


class Order(Aggregate):
    customer_id = Identifier()
    status = String(default="new")
    shipping = ValueObjectField(Address)
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):
    sku = String(max_length=20)
    price = Float()


class Customer(Aggregate, stream_category="customers"):
    name = String(max_length=50)


class Email(ValueObject, part_of=Customer):
    address = String(max_length=254)
