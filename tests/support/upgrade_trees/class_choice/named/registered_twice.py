from protean import Domain

domain = Domain()


class Order:
    named = True


Order = domain.aggregate(Order)
domain.register(Order)
