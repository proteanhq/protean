from protean import Domain
from protean.fields import String

domain = Domain(name="Unbuildable")


@domain.aggregate
class Order:
    name = String()


@domain.domain_service(part_of=["Order", "Order"])
class Pricing:
    pass
