from protean import Aggregate, Domain, ValueObject
from protean.fields import Auto, Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="ValueObjectField")


class Money(ValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, required=True)


class Address(ValueObject):
    street: String(required=True)
    city: String(required=True)
    state: String(required=True)
    postal_code: String(required=True)
    country: String(max_length=2, required=True)


# --8<-- [start:order]
class Order(Aggregate):
    order_id: Auto(identifier=True)
    total = ValueObjectField(Money, required=True)
    shipping_address = ValueObjectField(Address)


# --8<-- [end:order]

domain.init()
