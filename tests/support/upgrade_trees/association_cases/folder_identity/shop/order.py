from other.customer import Customer

from protean.fields import Reference
from shop import d


@d.aggregate
class Order:
    buyer = Reference(Customer)
