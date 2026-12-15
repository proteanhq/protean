from protean import Aggregate
from protean.fields import String


class Marked(Aggregate):
    __protean_framework_built__ = True

    name = String()
