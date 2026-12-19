from protean import Aggregate
from protean.fields import String


class Stray(Aggregate):
    name = String()
