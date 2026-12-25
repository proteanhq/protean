from protean import Aggregate
from protean.fields import String


class Keyed(Aggregate, abstract=True):
    code = String(identifier=True, max_length=5)
