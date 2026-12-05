from protean import Domain
from protean.fields import Integer, String

domain = Domain(name="Shop")


@domain.aggregate(indexes=[])
class Product:
    name = String(max_length=100)
    price = Integer()
