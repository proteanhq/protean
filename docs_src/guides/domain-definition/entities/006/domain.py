from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


# --8<-- [start:persist]
domain.init()

with domain.domain_context():
    order = Order(number="ORD-1", items=[OrderItem(product_name="Widget", quantity=2)])

    repo = domain.repository_for(Order)
    repo.add(order)  # Persists the order AND all its OrderItems
# --8<-- [end:persist]

# --8<-- [start:navigation]
with domain.domain_context():
    # Access parent aggregate from entity
    order_item = order.items[0]
    # The Order object
    parent_order = order_item.order  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    # The Order's ID value
    order_id = order_item.order_id  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
# --8<-- [end:navigation]
