from other import d
from protean.fields import String


@d.aggregate
class Customer:
    name = String(max_length=5)
