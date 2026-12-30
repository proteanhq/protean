from shop.orders import *

from protean import Domain

domain = Domain()

try:
    import stripe  # noqa: F401

    class Order:
        pass

except ImportError:
    pass

domain.aggregate(Order)
