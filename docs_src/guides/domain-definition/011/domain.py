# --8<-- [start:full]
from protean import Domain, ValueObject
from protean.fields import Decimal, String

domain = Domain()


class Balance(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)


# --8<-- [end:full]

domain.init()
