from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


class Helper(Order := Other):
    pass


domain.aggregate(Order)
