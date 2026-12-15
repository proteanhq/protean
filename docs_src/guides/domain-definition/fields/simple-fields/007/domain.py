# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Boolean, String

domain = Domain()


class User(Aggregate):
    name: String(required=True)
    subscribed: Boolean(default=False)


# --8<-- [end:full]

domain.init()
