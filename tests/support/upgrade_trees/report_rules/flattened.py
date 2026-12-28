import settings
from models import Depot, Order, PlaceOrder

Order(shipping_address_city="Pune")  # FLATTENED_VALUE_OBJECT_NAME
Order(shipping_address=None)
Order(town="Pune")  # FLATTENED_VALUE_OBJECT_NAME
Order(city="Pune")
PlaceOrder(address_city="Pune")  # FLATTENED_VALUE_OBJECT_NAME
PlaceOrder(shipping_address_city="Pune")
Depot(location_city="Pune")
Depot(billing_city="Pune")
order = Order()
print(order.shipping_address_city)  # FLATTENED_VALUE_OBJECT_NAME
print(order.shipping_address.city)
order.shipping_address_city = "Pune"  # FLATTENED_VALUE_OBJECT_NAME
order.shipping_address = None
print(order.town)  # FLATTENED_VALUE_OBJECT_NAME
print(order.contact_id)
print(order.location_city)
billed_city = order.billing_city
order.shipping_address_city()
print(settings.shipping_address_city)
print(order.address_city + order.address_city)  # FLATTENED_VALUE_OBJECT_NAME
