from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    global stream
    stream = "holder"

    class Inner:
        domain.aggregate(Order, stream_category=stream)
