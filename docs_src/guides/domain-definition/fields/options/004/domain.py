# --8<-- [start:full]
from protean import Aggregate
from protean.domain import Domain
from protean.fields import List, String

domain = Domain()


def standard_topics():
    return ["Music", "Cinema", "Politics"]


class Adult(Aggregate):
    name: String(max_length=255)
    topics: List(default=standard_topics)


# --8<-- [end:full]

domain.init()
