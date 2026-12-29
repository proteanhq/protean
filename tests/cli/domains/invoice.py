from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="SnapshotLayoutApp")


class Invoice(Aggregate):
    number: str | None = field(max_length=50, default=None)
