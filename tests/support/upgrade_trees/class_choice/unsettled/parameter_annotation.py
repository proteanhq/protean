from protean import Domain

domain = Domain()


class Other:
    pass


class Order:
    pass


def helper(value: (Order := Other)):
    return value


domain.aggregate(Order)
