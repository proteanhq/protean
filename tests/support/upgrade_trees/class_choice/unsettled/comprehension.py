from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


found = [Order := item for item in [Other]]  # noqa: F811

domain.aggregate(Order)
