from protean import Domain
from protean.fields import String

shop = Domain()


@shop.aggregate
class Order:
    name = String(max_length=5, required=True)
