# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Float, String

domain = Domain()


class Account(Aggregate):
    name: String(max_length=255)
    balance: Float(default=0.0)


# --8<-- [end:full]

domain.init()
