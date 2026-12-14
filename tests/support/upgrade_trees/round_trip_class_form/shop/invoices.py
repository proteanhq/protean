from protean import Aggregate
from protean.fields import Float


class Invoice(Aggregate):
    total = Float()
