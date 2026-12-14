from shop.billing.domain import billing
from shop.domain import shop


@billing.aggregate
class Invoice:
    pass


@shop.aggregate
class Receipt:
    pass
