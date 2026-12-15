from protean import Aggregate, Domain
from protean.fields import Integer, String

domain: Domain = globals()["domain"]


class Order(Aggregate, domain=domain):
    name = String(max_length=50)
    discount = Integer()
