from protean import Aggregate, Domain

domain = Domain()

try:
    from orders import Order
except ImportError:

    class Order(Aggregate):
        pass


domain.register(Order)
