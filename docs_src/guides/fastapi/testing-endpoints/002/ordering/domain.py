# --8<-- [start:domain]
from protean import Aggregate, Domain

ordering_domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_name: str


# --8<-- [end:domain]

ordering_domain.init()
