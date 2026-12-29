from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


class Base:
    def __init_subclass__(cls, found):
        pass


class Helper(Base, found=(Order := Other)):
    pass


domain.aggregate(Order)
