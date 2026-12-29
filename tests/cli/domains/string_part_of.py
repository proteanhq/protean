from protean import Aggregate, Domain, DomainService

domain = Domain(__name__)


class Order(Aggregate, domain=domain):
    title: str | None = None


class Inventory(Aggregate, domain=domain):
    sku: str | None = None


class Placement(DomainService, part_of=["Order", "Inventory"], domain=domain):
    pass
