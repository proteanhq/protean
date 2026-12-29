from store import Order, OrderItem


def place():
    order = Order()
    order.add_items(OrderItem(sku="A"))
    return order
