from protean import Domain
from protean.fields import Reference, field

d = Domain()
OPTIONS = {"default_factory": list}


@d.aggregate
class Order:
    id: str = field(identifier=True, max_length=36)
    items: list["Item"] = field(**OPTIONS)


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)
