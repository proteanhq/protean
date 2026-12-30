# --8<-- [start:aggregate]
from protean import Aggregate, Domain

domain = Domain(name="Accounts")


class User(Aggregate):
    name: str


# --8<-- [end:aggregate]

domain.init()
