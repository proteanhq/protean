# --8<-- [start:full]
import decimal

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4)


# --8<-- [end:full]

domain.init()
