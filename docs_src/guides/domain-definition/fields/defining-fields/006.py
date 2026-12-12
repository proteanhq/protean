# --8<-- [start:full]
from datetime import date

from protean import Domain
from protean.fields import field

domain = Domain()


@domain.aggregate
class Customer:
    name: str = field()
    born_on: date
    nickname: str | None = None
    loyalty_points: int = 0
    tags: list[str] = field(default_factory=list)


# --8<-- [end:full]
