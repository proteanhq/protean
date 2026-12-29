# --8<-- [start:full]
from datetime import date, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str | None = field(max_length=255, default=None)
    published_on: date = field(default_factory=lambda: datetime.today().date())


# --8<-- [end:full]

domain.init()
