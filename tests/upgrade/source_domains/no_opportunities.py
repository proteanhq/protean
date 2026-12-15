from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Opp")


class User(Aggregate, domain=domain):
    name = String()
