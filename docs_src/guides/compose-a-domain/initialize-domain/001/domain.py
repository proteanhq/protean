from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class User(Aggregate):
    name: String(max_length=50)


# --8<-- [start:init]
domain.init()
# --8<-- [end:init]
