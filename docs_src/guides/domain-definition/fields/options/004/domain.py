# --8<-- [start:full]
from typing import Any

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain()


def standard_topics():
    return ["Music", "Cinema", "Politics"]


class Adult(Aggregate):
    name: str | None = field(max_length=255, default=None)
    topics: list[Any] = field(default_factory=standard_topics)


# --8<-- [end:full]

domain.init()
