from protean.fields import String
from protean.fields.embedded import ValueObject
from shop.domain import shop


@shop.value_object
class Address:
    street = String()


@shop.aggregate
class Customer:
    address = ValueObject(Address)
