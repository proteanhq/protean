from shop.domain import shop
from shop.orders import Order

shop.register(Order, stream_category="orders")
