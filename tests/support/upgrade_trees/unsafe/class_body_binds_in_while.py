from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    done = False
    while not done:
        domain.aggregate(Order, stream_category=stream)
        stream = "orders"
        done = True
