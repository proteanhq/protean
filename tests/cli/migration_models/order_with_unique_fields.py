from protean import Domain
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Order:
    name = String(max_length=50, unique=True)
    status = String(max_length=10, unique=True)
