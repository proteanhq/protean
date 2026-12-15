from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Accounts")


# --8<-- [start:aggregate]
class User(Aggregate):
    email: String(required=True, unique=True)
    name: String(max_length=100)


# --8<-- [end:aggregate]

domain.init()
