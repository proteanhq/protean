from protean import Domain
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Order:
    name = String(max_length=50)
    status = String(max_length=10)
