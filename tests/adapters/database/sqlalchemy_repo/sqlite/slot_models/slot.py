import datetime

from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Slot(Aggregate):
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None
    tags: set[str] | None = None
