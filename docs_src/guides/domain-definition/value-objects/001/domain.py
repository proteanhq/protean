from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Identity")


class Email(ValueObject):
    address: str = field(max_length=254)


# --8<-- [start:aggregate]
class User(Aggregate):
    email: "Email | None" = None
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)


# --8<-- [end:aggregate]

domain.init()
