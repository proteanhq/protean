from protean import Domain

domain = Domain()


class Order:
    named = False


class Order:  # noqa: F811
    named = True


domain.aggregate(Order)
