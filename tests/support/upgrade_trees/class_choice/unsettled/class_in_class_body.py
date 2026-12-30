from protean import Domain

domain = Domain()


class Order:
    pass


class Holder:
    class Order:
        pass

    domain.aggregate(Order)
