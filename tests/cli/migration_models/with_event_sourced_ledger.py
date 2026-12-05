from protean import Domain
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Product:
    name = String(max_length=50)


@domain.aggregate(event_sourced=True)
class Ledger:
    title = String(max_length=50)
