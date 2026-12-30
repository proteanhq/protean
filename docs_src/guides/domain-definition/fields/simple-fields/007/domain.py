# --8<-- [start:full]
from protean import Aggregate, Domain

domain = Domain()


class User(Aggregate):
    name: str
    subscribed: bool = False


# --8<-- [end:full]

domain.init()
