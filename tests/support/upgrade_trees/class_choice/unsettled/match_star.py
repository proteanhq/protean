from protean import Domain

domain = Domain()


class Order:
    pass


class Other:
    pass


match [Other]:
    case [*Order]:  # noqa: F811
        pass

domain.aggregate(Order)
