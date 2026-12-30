# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import auto

domain = Domain(name="Accounts")


class User(Aggregate):
    user_id: str = auto(identifier=True)
    name: str


# --8<-- [end:aggregate]

domain.init()
