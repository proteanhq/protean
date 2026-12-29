# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class User(Aggregate):
    email: str = field(max_length=255, unique=True)
    roles: list[str] = field(default_factory=list)


# --8<-- [end:full]

domain.init()
