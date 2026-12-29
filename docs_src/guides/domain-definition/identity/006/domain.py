# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


class User(Aggregate):
    email: str = field(identifier=True, max_length=254)
    name: str


# --8<-- [end:aggregate]

domain.init()
