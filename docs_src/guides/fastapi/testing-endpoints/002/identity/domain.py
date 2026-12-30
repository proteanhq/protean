# --8<-- [start:domain]
from protean import Aggregate, Domain

identity_domain = Domain(name="Identity")


class Customer(Aggregate):
    name: str


# --8<-- [end:domain]

identity_domain.init()
