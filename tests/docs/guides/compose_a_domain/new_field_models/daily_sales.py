from protean import Aggregate, Domain
from protean.fields import Integer

domain: Domain = globals()["domain"]


class DailySales(Aggregate, database="reporting"):
    total = Integer()


domain.register(DailySales)
