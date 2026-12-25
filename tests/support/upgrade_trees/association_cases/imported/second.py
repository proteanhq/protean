from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Order:
    number = String(identifier=True, max_length=5)
