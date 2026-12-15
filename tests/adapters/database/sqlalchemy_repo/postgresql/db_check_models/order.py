from protean import Aggregate, Domain
from protean.fields import String

domain: Domain = globals()["domain"]


class Order(Aggregate, domain=domain):
    name = String(max_length=50)
