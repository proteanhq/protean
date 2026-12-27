from protean import Domain

slot = "imported"
d = Domain()


@d.aggregate
class Order:
    slot = "fields"


@d.entity(part_of=Order)
class Item:
    slot = "order"


@d.entity(part_of=Order)
class Note:
    text: str
