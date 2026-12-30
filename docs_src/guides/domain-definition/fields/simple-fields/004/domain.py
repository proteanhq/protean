# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Account(Aggregate):
    name: str | None = field(max_length=255, default=None)
    balance: float = 0.0


# --8<-- [end:full]

domain.init()
