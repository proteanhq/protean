from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Shop")


# --8<-- [start:aggregate]
class OrderItem(Entity, part_of="Order"):
    sku: str
    quantity: int = 1


class Shipment(Entity, part_of="Order"):
    carrier: str


class Order(Aggregate):
    customer: str
    items: list[OrderItem]
    shipment: Shipment | None = None
    notes: list["Note"] = field(default_factory=list)


class Note(Entity, part_of=Order):
    text: str


# --8<-- [end:aggregate]

# --8<-- [start:usage]
domain.init()

with domain.domain_context():
    order = Order(customer="Ana", items=[OrderItem(sku="A-1")])
    order.items.append(OrderItem(sku="B-2", quantity=2))

    # From child to parent
    item = order.items[0]
    # The Order object
    parent = item.order  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    # The Order's ID value
    parent_id = item.order_id  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
# --8<-- [end:usage]
