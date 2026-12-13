from shop.domain import shop

OPTIONS = {"stream_category": "refunds"}


@shop.aggregate(**OPTIONS)
class Refund:
    pass
