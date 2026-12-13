# Orders and their mixins.
from shop.domain import shop


class AuditMixin:
    audited = True


@shop.aggregate
class Order(AuditMixin):  # the order
    pass


@shop.aggregate(abstract=True)
class Base:
    pass


@shop.aggregate(is_event_sourced=True)
class Ledger:
    pass


@shop.aggregate(is_event_sourced=True, event_sourced=False)
class Journal:
    pass
