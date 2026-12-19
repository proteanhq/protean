from protean import Aggregate
from protean.fields import String


class Loose(Aggregate):
    name = String()
