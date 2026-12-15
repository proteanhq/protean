from protean import Aggregate
from protean.fields import String


class Invoice(Aggregate):
    number = String()
