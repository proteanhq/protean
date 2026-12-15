# --8<-- [start:full]
from protean import Aggregate
from protean.domain import Domain
from protean.fields import Date, String

publishing = Domain()


class Post(Aggregate):
    name: String(max_length=50)
    created_on: Date()


# --8<-- [end:full]

publishing.init()
