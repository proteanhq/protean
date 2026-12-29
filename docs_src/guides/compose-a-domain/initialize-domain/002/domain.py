from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


domain.register(User)

# --8<-- [start:init-without-traversal]
domain.init(traverse=False)
# --8<-- [end:init-without-traversal]
