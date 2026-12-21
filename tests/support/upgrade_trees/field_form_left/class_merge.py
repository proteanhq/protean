from protean import Domain
from protean.fields import Date, String

shop = Domain()


@shop.aggregate
class Order:
    name = String(max_length=5, required=True)
    born_on = Date(required=True)
