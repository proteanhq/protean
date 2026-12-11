from protean import Domain
from protean.fields import Integer

domain: Domain = globals()["domain"]


@domain.aggregate(database="reporting")
class DailySales:
    total = Integer()
