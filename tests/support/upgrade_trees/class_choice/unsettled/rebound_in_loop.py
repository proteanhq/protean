from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


for _ in range(2):
    domain.aggregate(Order)
    Order = Other
