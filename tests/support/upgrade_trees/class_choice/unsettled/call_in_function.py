from protean import Domain

domain = Domain()


class Order:
    pass


def register():
    domain.aggregate(Order)


class Order:  # noqa: F811
    pass
