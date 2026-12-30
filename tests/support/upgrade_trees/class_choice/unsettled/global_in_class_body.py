from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


class Registry:
    global Order
    Order = Other


domain.aggregate(Order)
