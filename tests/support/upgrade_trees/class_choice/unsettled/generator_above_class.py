from protean import Domain

domain = Domain()


class Other:
    pass


pending = ((Order := item) for item in [Other])


class Order:  # noqa: F811
    pass


next(pending)
domain.aggregate(Order)
