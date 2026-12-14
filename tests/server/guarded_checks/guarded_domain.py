from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Guarded")


class Lamp(Aggregate):
    colour = String()


domain.register(Lamp)
