# --8<-- [start:aggregate]
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Banking")


class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: float = field(min_value=0)


class Account(Aggregate):
    owner: str = field(max_length=100)
    balance: Money | None = None


# --8<-- [end:aggregate]

domain.init()
