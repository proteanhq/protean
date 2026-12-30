from protean import Domain

domain = Domain()


class Order:
    pass


try:
    from orders import Order
except ImportError:
    print("no orders")

domain.aggregate(Order)
