from protean import Aggregate, Domain
from protean.fields import Integer, String

domain: Domain = globals()["domain"]


class Product(Aggregate):
    name = String(max_length=50)
    price = Integer(required=True)


domain.register(Product)
