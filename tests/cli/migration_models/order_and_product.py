from protean import Domain
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Order:
    name = String(max_length=50)


@domain.aggregate
class Product:
    title = String(max_length=50)
