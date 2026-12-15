from protean import Aggregate
from protean.fields import String


class Named(Aggregate, abstract=True):
    name = String()
