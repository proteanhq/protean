from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


for _label in ("orders",):

    class Holder:
        domain.aggregate(Order, stream_category=stream)
        stream = "orders"
