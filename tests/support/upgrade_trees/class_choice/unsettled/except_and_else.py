from protean import Domain

domain = Domain()

try:
    import json  # noqa: F401
except ImportError:

    class Order:
        pass

else:

    class Order:
        pass


domain.aggregate(Order)
