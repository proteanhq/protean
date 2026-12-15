from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain(name="Shop")


class Product(Aggregate, indexes=[]):
    name = String(max_length=100)
    price = Integer()
