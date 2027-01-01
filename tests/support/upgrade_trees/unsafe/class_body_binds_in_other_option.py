from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    domain.aggregate(Order, provider=(stream := "orders"), stream_category=stream)
