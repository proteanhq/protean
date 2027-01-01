from protean import Aggregate, Domain

domain = Domain(name="Shop")
stream = "module"


class Order(Aggregate):
    named = True


class Holder:
    stream = "orders"
    domain.register(Order, stream_category=stream)
