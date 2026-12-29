from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


def wrap(cls):
    return Other


Order = wrap(Order)
domain.aggregate(Order)
