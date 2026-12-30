from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


# --8<-- [start:aggregate]
class Customer(Aggregate):
    email: str = field(max_length=254)
    phone: str | None = field(max_length=20, default=None)
    fax: str | None = field(
        max_length=20, deprecated={"since": "2.1", "removal": "2.3"}, default=None
    )


# --8<-- [end:aggregate]

domain.init()
