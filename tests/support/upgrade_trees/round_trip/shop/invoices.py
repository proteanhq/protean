from protean.core.aggregate import BaseAggregate
from protean.fields import Float
from shop.domain import shop


class Invoice(BaseAggregate):
    total = Float()


shop.register(Invoice)
