from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class User(Aggregate):
    name: String(max_length=50)


domain.register(User)

# --8<-- [start:init-without-traversal]
domain.init(traverse=False)
# --8<-- [end:init-without-traversal]
