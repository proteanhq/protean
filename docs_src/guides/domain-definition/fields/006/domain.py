from protean import Aggregate, Domain
from protean.fields import String, field

domain = Domain(name="Accounts")


# --8<-- [start:aggregate]
class User(Aggregate):
    email: String(required=True, unique=True)
    name: str | None = field(max_length=100, default=None)


# --8<-- [end:aggregate]

domain.init()
