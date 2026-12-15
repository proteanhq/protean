# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Dict, String

domain = Domain()


class UserEvent(Aggregate):
    name: String(max_length=255)
    payload: Dict()


# --8<-- [end:full]

domain.init()
