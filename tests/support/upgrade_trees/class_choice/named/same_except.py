from protean import Domain

domain = Domain()

try:
    import json  # noqa: F401
except ImportError:

    class Order:
        named = True

    domain.aggregate(Order)
else:

    class Order:
        named = False
