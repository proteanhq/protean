from protean import Domain
from protean.fields import String

d = Domain()


@d.value_object
class Address:
    order_id = String(max_length=5)


@d.aggregate
class Order:
    home: Address | None = None
