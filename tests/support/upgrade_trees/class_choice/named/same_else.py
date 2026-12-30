from protean import Domain

domain = Domain()

try:
    import json  # noqa: F401
except ImportError:

    class Order:
        named = False

else:

    class Order:
        named = True

    domain.aggregate(Order)
