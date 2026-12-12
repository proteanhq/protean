from protean import Domain
from protean.fields import String

domain: Domain = globals()["domain"]


@domain.aggregate
class Product:
    name = String(max_length=50)
