from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Users", config={})


# --8<-- [start:aggregate]
class User(Aggregate, database="sqlite"):  # (1)
    name: str | None = field(max_length=50, default=None)
    email: str | None = field(max_length=254, default=None)


# --8<-- [end:aggregate]

domain.init()
