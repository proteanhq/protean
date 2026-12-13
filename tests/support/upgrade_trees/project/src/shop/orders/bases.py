from protean import Aggregate
from protean.core.aggregate import BaseAggregate
from shop.domain import shop


class AuditMixin:
    audited = True


@shop.aggregate
class Basket(BaseAggregate, AuditMixin):
    pass


@shop.aggregate
class Wishlist(Aggregate):
    pass
