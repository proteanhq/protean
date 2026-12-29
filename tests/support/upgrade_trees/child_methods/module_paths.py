"""A class that this module reaches through an import of its module."""

import shop


def close(order: shop.Order, obj, item):
    order.remove_items(item)
    obj.remove_items(item)
