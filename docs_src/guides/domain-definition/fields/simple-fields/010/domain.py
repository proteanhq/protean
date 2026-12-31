from protean import Aggregate, Domain

domain = Domain(name="Publishing")


# --8<-- [start:timestamp]
import datetime

from protean.fields import field, timestamp


class Article(Aggregate):
    title: str | None = field(max_length=100, default=None)
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


# --8<-- [end:timestamp]

domain.init()
