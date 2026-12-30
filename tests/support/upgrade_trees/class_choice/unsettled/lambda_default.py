from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


helper = lambda found=(Order := Other): found  # noqa: F811

domain.aggregate(Order)
