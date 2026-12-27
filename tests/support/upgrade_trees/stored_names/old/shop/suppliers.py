# isort: skip_file
from protean.fields import String, ValueObject
from shop.domain import shop


@shop.value_object
class Address:
    city = String(max_length=40, referenced_as="locality")


@shop.aggregate
class Supplier:
    name = String(max_length=50)
    shipping_address = ValueObject(Address)
