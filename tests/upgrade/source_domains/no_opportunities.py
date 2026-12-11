from protean import Domain
from protean.fields import String

domain = Domain(name="Opp")


@domain.aggregate
class User:
    name = String()
