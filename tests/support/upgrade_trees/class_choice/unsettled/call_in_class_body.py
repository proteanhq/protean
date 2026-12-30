from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


class Holder:
    Order = Other
    domain.aggregate(Order)
