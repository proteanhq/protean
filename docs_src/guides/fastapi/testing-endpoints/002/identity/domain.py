# --8<-- [start:domain]
from protean import Aggregate, Domain
from protean.fields import String

identity_domain = Domain(name="Identity")


class Customer(Aggregate):
    name = String(required=True)


# --8<-- [end:domain]

identity_domain.init()
