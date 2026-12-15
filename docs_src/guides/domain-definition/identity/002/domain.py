# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain(name="Accounts")


class User(Aggregate):
    user_id: Auto(identifier=True)
    name: String(required=True)


# --8<-- [end:aggregate]

domain.init()
