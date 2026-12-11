from protean import Domain
from protean.fields import String

domain = Domain(name="Lonely")


@domain.aggregate
class Order:
    name = String()
