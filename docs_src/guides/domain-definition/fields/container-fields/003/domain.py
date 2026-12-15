# --8<-- [start:full]
from protean import Aggregate, Domain, ValueObject
from protean.fields import Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Balance(ValueObject):
    """A composite amount object, containing two parts:
    * currency code - a three letter unique currency code
    * amount - a float value
    """

    currency: String(max_length=3, required=True)
    amount: Float(required=True, min_value=0.0)


class Account(Aggregate):
    balance = ValueObjectField(Balance)
    name: String(max_length=30)


# --8<-- [end:full]

domain.init()
