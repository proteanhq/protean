from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Customers")


# --8<-- [start:aggregate]
class Address(ValueObject):
    street: String(max_length=200)
    city: String(max_length=100)
    zip_code: String(max_length=10)


class Customer(Aggregate):
    name: String(max_length=100)
    billing_address = ValueObjectField(Address)


# --8<-- [end:aggregate]

domain.init()
