# --8<-- [start:aggregate]
from protean import Aggregate, Domain, ValueObject
from protean.fields import Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Banking")


class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Float(min_value=0, required=True)


class Account(Aggregate):
    owner: String(max_length=100, required=True)
    balance = ValueObjectField(Money)


# --8<-- [end:aggregate]

domain.init()
