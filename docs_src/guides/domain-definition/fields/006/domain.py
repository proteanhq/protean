from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


# --8<-- [start:aggregate]
class User(Aggregate):
    email: str = field(max_length=255, unique=True)
    name: str | None = field(max_length=100, default=None)


# --8<-- [end:aggregate]

domain.init()
