from protean import Domain
from protean.fields import String

d = Domain()


class Printer:
    item: "Item"


@d.aggregate
class Order:
    name: str


@d.entity(part_of=Order)
class Item:
    printer_id = String(max_length=5)
