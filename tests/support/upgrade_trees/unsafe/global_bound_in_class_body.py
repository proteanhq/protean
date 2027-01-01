from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    global stream
    stream = "holder"
    domain.aggregate(Order, stream_category=max(["m"], key=lambda _: stream))
