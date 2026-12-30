from protean import Domain

domain = Domain()


class Order:
    named = True


if domain.name:
    domain.aggregate(Order)
else:

    class Order:
        named = False
