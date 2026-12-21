from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Edited")


class Invoice(Aggregate):
    name = String(max_length=50)
