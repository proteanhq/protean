from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Good")


class Thing(Aggregate):
    name: String()


domain.init()
