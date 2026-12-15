# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import List, String

domain = Domain()


class User(Aggregate):
    email: String(max_length=255, required=True, unique=True)
    roles: List(content_type=String)


# --8<-- [end:full]

domain.init()
