from protean import Domain
from protean.fields import String

domain = Domain(name="Good")


@domain.aggregate
class Thing:
    name: String()
