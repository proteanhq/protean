from protean import Domain
from shop.domain import shop

LOCAL = Domain


@shop.aggregate
class Order:
    pass


@shop.event(part_of=Order)
class OrderPlaced:
    pass
