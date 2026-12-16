from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Identity")


# --8<-- [start:options]
class User(Aggregate, limit=50, fact_events=True):
    name = String(required=True)


# --8<-- [end:options]

domain.init()
