from protean import Domain

domain = Domain()


class Other:
    pass


class Order:
    pass


def helper() -> (Order := Other):
    pass


domain.aggregate(Order)
