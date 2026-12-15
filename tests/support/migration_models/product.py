from protean import Aggregate
from protean.fields import String


class Product(Aggregate):
    name = String(max_length=50)
