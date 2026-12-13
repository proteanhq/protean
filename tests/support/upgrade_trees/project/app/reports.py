from shop.domain import shop


class AuditMixin:
    audited = True


@shop.aggregate
class Report:
    pass


@shop.aggregate(stream_category="orders")
class Order(AuditMixin):
    pass
