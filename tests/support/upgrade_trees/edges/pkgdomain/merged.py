from pkgdomain import domain


@domain.aggregate
class Order:
    pass


domain.register(Order, stream_category="orders")
