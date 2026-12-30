# --8<-- [start:full]
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    """A composite amount object, containing two parts:
    * currency code - a three letter unique currency code
    * amount - a float value
    """

    currency: str = field(max_length=3)
    amount: float = field(min_value=0.0)


class Account(Aggregate):
    balance: Balance | None = None
    name: str | None = field(max_length=30, default=None)


# --8<-- [end:full]

domain.init()
