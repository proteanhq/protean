from protean import Domain

domain = Domain()


class Order:
    pass


if domain.name:
    Order = object

domain.aggregate(Order)
