from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


# --8<-- [start:init]
domain.init()
# --8<-- [end:init]
