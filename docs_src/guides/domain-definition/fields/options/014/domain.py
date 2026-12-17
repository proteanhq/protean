# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


class Account(Aggregate):
    email: str = field(max_length=254)
    signup_channel: str = field(max_length=20, frozen=True)


# --8<-- [end:full]

domain.register(Account)
domain.init(traverse=False)
