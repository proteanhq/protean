from reexport.core import VERSION, shop


@shop.aggregate
class Order:
    pass


print(VERSION)
