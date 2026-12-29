"""Functions of another module, which the shop calls."""


def find_all(order) -> list:
    return list(order.items)


def find_one(order) -> "OrderItem":  # noqa: F821
    return order.items[0]
