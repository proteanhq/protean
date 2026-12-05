from protean import Domain
from protean.fields import String

domain = Domain(__name__)


@domain.aggregate
class Order:
    title = String()


@domain.aggregate
class Inventory:
    sku = String()


@domain.domain_service(part_of=["Order", "Inventory"])
class Placement:
    pass
