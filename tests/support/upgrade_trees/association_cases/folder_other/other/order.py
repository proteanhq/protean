from other import d
from protean.fields import String


@d.entity(part_of="Basket")
class Order:
    name = String(max_length=5)
