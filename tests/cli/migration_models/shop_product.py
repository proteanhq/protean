from protean import Domain
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate(database="shop")
class Product:
    name = String(max_length=50)
