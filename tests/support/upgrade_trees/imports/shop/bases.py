from protean.core.aggregate import BaseAggregate
from shop.domain import shop


@shop.aggregate
class Order(BaseAggregate):
    pass
