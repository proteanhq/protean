from protean import Domain

domain = Domain()


class Order:
    pass


if domain.name:

    class Order:
        pass

else:
    domain.aggregate(Order)
