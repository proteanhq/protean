from protean.fields import String
from shop import d


@d.entity(part_of="Cart")
class Order:
    name = String(max_length=5)
