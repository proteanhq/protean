from protean import Domain

domain = Domain()


class Order:
    named = True


class Holder:
    label = "orders"
    domain.aggregate(Order)
