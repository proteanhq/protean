from protean import Domain
from protean.fields import Integer, String

domain: Domain = globals()["domain"]


@domain.aggregate
class Product:
    name = String(max_length=50)
    price = Integer(required=True, default=0)
