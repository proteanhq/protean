from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="SnapshotLayoutApp")


class Invoice(Aggregate):
    number = String(max_length=50)
