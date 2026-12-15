# --8<-- [start:full]
from datetime import datetime

from protean import Aggregate, Domain
from protean.fields import Date, String

domain = Domain()


class Post(Aggregate):
    title: String(max_length=255)
    published_on: Date(default=lambda: datetime.today().date())


# --8<-- [end:full]

domain.init()
