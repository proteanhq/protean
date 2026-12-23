from protean import Aggregate
from protean.fields import Integer, String


class Product(Aggregate):
    name = String(max_length=50)
    sku = String(max_length=20, unique=True)
    price = Integer()
