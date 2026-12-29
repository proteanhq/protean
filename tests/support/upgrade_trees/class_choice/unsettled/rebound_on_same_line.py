from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


# fmt: off
Order = Other; domain.aggregate(Order)  # noqa: F811
