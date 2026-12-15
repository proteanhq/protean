# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Accounts")


class User(Aggregate):
    email: String(identifier=True, required=True, max_length=254)
    name: String(required=True)


# --8<-- [end:aggregate]

domain.init()
