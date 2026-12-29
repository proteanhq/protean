from protean import Domain

domain = Domain()

try:
    import json  # noqa: F401

    class Order:
        pass

except ImportError:

    class Order:
        pass


domain.aggregate(Order)
