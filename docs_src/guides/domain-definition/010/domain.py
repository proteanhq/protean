# --8<-- [start:full]
from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.fields import Decimal, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Balance(ValueObject):
    """A composite amount object, containing two parts:
    * currency code - a three letter unique currency code
    * amount - a decimal value
    """

    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


class Account(Aggregate):
    balance = ValueObjectField(Balance)
    name: String(max_length=30)


# --8<-- [end:full]

domain.init()
