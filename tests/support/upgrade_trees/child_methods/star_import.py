"""A class that a star import brings, and a handler with a keyword-only parameter."""

from shop import *


async def close(obj, *, order: Order, item):
    order.remove_items(item)
    obj.remove_items(item)
