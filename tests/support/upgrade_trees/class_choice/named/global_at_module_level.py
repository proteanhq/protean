from protean import Domain

domain = Domain()

global Order  # noqa: PLW0604


class Order:
    named = True


domain.aggregate(Order)
