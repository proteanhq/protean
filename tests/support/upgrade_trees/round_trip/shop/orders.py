from protean.fields import Float, HasMany, Identifier, String, ValueObject
from shop.domain import shop


@shop.value_object
class Address:
    street = String(max_length=50)
    city = String(max_length=30)


@shop.aggregate
class Order:
    customer_id = Identifier()
    status = String(default="new")
    shipping = ValueObject(Address)
    items = HasMany("LineItem")


@shop.entity(part_of=Order)
class LineItem:
    sku = String(max_length=20)
    price = Float()


@shop.aggregate(stream_category="customers")
class Customer:
    name = String(max_length=50)


@shop.value_object(part_of=Customer)
class Email:
    address = String(max_length=254)
