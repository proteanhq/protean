# --8<-- [start:full]
from datetime import date

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Customer(Aggregate):
    name: str = field()
    born_on: date
    nickname: str | None = None
    loyalty_points: int = 0
    tags: list[str] = field(default_factory=list)


# --8<-- [end:full]

domain.init()
