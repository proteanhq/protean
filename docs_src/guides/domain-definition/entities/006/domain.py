from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Integer, String

domain = Domain()


class Order(Aggregate):
    number: String(max_length=20)
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_name: String(max_length=100)
    quantity: Integer()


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
    parent_order = order_item.order  # Order object
    order_id = order_item.order_id  # Order's ID value
# --8<-- [end:navigation]
