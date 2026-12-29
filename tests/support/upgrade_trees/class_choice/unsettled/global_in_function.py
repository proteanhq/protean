from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


def swap():
    global Order
    Order = Other


swap()
domain.aggregate(Order)
