from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


def keep(value):
    return lambda found: found


@keep(Order := Other)  # noqa: F811
def helper():
    pass


domain.aggregate(Order)
