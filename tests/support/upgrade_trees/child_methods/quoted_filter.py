"""A quoted name of a class that this module does not import."""
# ruff: noqa: F821


def close(order: "Order"):
    stale = order.filter_items(sku="A")
    order.remove_items(stale)
