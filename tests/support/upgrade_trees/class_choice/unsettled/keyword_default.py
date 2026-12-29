from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


def helper(*, found=(Order := Other)):  # noqa: F811
    return found


domain.aggregate(Order)
