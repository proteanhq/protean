from protean import Domain
from protean.fields import Integer, String

domain: Domain = globals()["domain"]


@domain.aggregate
class Order:
    name = String(max_length=50)
    discount = Integer()
