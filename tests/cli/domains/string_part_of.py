from protean import Aggregate, Domain, DomainService
from protean.fields import String

domain = Domain(__name__)


class Order(Aggregate, domain=domain):
    title = String()


class Inventory(Aggregate, domain=domain):
    sku = String()


class Placement(DomainService, part_of=["Order", "Inventory"], domain=domain):
    pass
