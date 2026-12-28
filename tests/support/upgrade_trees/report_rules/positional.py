import models
from elsewhere import Invoice
from models import (
    Address,
    Customer,
    FindOrder,
    Fulfilment,
    Order,
    OrderList,
    OrderPlaced,
    PlaceOrder,
)
from models import Order as Purchase

data = {"name": "x"}
extra = {}
args = []

Order({"name": "x"})  # POSITIONAL_CONSTRUCTION
Order(name="x")
Order(data)  # POSITIONAL_CONSTRUCTION
Order(**data)
Order(*args)  # POSITIONAL_CONSTRUCTION
Invoice(data)
Customer({"name": "x"})  # POSITIONAL_CONSTRUCTION
Customer(data)  # POSITIONAL_CONSTRUCTION
Customer(*args)  # POSITIONAL_CONSTRUCTION
Address({"city": "x"})  # POSITIONAL_CONSTRUCTION
Address(data)  # POSITIONAL_CONSTRUCTION
Address(*args)  # POSITIONAL_CONSTRUCTION
PlaceOrder({"address": None})  # POSITIONAL_CONSTRUCTION
PlaceOrder(data)  # POSITIONAL_CONSTRUCTION
PlaceOrder(*args)  # POSITIONAL_CONSTRUCTION
OrderPlaced({"code": "x"})  # POSITIONAL_CONSTRUCTION
OrderPlaced(data)  # POSITIONAL_CONSTRUCTION
OrderPlaced(*args)  # POSITIONAL_CONSTRUCTION
FindOrder({"code": "x"})  # POSITIONAL_CONSTRUCTION
FindOrder(data)  # POSITIONAL_CONSTRUCTION
FindOrder(*args)  # POSITIONAL_CONSTRUCTION
OrderList({"code": "x"})  # POSITIONAL_CONSTRUCTION
OrderList(data)  # POSITIONAL_CONSTRUCTION
OrderList(*args)  # POSITIONAL_CONSTRUCTION
Fulfilment({"code": "x"})  # POSITIONAL_CONSTRUCTION
Fulfilment(data)  # POSITIONAL_CONSTRUCTION
Fulfilment(*args)  # POSITIONAL_CONSTRUCTION
Purchase(data, name="y")  # POSITIONAL_CONSTRUCTION
models.Order({"name": "x"}, name="y")  # POSITIONAL_CONSTRUCTION
Order({"full name": "x"})  # POSITIONAL_CONSTRUCTION
Order(data, extra)  # POSITIONAL_CONSTRUCTION
Order("x")  # POSITIONAL_CONSTRUCTION
Order(["x"])  # POSITIONAL_CONSTRUCTION
Order(data or extra)  # POSITIONAL_CONSTRUCTION
Order({"shipping_address": {"city": "Pune"}})  # POSITIONAL_CONSTRUCTION
print(data)


def build(Order):
    return Order(data)
