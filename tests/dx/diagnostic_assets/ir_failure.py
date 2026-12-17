from protean import Aggregate, Domain, DomainService
from protean.fields import String

domain = Domain(name="Unbuildable")


class Order(Aggregate):
    name = String()


class Pricing(DomainService, part_of=["Order", "Order"]):
    pass
