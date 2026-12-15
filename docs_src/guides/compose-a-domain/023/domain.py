# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain()


class User(Aggregate):
    user_id: Auto(identifier=True)
    name: String(required=True)


# --8<-- [end:full]

domain.init()
