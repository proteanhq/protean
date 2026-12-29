from protean import Aggregate, Domain, DomainService
from protean.fields import field

domain = Domain(name="Unbuildable")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class Pricing(DomainService, part_of=["Order", "Order"]):
    pass
