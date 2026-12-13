from shop.domain import shop


@shop.aggregate("refunds")
class Refund:
    pass
