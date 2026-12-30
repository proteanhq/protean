from protean import Domain

domain = Domain()


class Order:
    named = False


class Order:  # noqa: F811
    named = True


for _ in range(1):
    domain.aggregate(Order)
