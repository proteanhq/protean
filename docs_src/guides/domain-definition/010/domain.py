# --8<-- [start:full]
import decimal

from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    """A composite amount object, containing two parts:
    * currency code - a three letter unique currency code
    * amount - a decimal value
    """

    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4, min_value=0)


class Account(Aggregate):
    balance: Balance | None = None
    name: str | None = field(max_length=30, default=None)


# --8<-- [end:full]

domain.init()
