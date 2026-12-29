from protean import Domain

domain = Domain()

try:
    from orders import Order
except ImportError:

    class Order:
        pass


domain.aggregate(Order)
