from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Order:
    code = String(identifier=True, max_length=5)
