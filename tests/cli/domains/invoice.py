from protean import Domain
from protean.fields import String

domain = Domain(name="SnapshotLayoutApp")


@domain.aggregate
class Invoice:
    number = String(max_length=50)
