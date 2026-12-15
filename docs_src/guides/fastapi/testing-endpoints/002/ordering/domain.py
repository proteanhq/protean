# --8<-- [start:domain]
from protean import Aggregate, Domain
from protean.fields import String

ordering_domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_name = String(required=True)


# --8<-- [end:domain]

ordering_domain.init()
