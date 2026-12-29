from protean import Domain

SHARED = 1
domain = Domain(name="stock")


@domain.aggregate
class Stock:
    pass
