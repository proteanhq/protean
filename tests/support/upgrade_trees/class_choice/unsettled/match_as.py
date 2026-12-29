from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


match Other:
    case object() as Order:  # noqa: F811
        pass

domain.aggregate(Order)
