from elsewhere import Invoice
from models import Address, Depot, Order, OrderItem

payload = {"city": "Pune"}
rows = [{"sku": "S1"}]

Order(shipping_address={"city": "Pune"})  # DICT_FOR_OBJECT
Order(shipping_address=payload)
Order(shipping_address=Address(city="Pune"))
Order(items=[OrderItem(sku="S1")])
Order(items=({"sku": "S1"},))
Order(shipping_address=dict(payload))  # DICT_FOR_OBJECT
Order(shipping_address=payload or {"city": "Pune"})
Order(shipping_address={"city": "Pune"} if rows else None)
Order(customer={"name": "A"})  # DICT_FOR_OBJECT
Order(customer=None)
Order(items=[{"sku": "S1"}])  # DICT_FOR_OBJECT
Order(items=[])
Order(items=[rows[0], {"sku": "S1"}])  # DICT_FOR_OBJECT
Order(items=rows)
Order(name={"city": "Pune"})
Invoice(shipping_address={"city": "Pune"})
Depot(payload={"city": "Pune"})  # DICT_FOR_OBJECT
order = Order()
order.shipping_address = {"city": "Pune"}  # DICT_FOR_OBJECT
order.shipping_address = payload
order.items = [{"sku": "S1"}]  # DICT_FOR_OBJECT
order.items = []
order.payload = {"city": "Pune"}
order.anything = {"city": "Pune"}
