from protean import Aggregate, Domain, Entity
from protean.fields import Auto, Float, HasMany, Identifier, Integer, String

domain = Domain(name="FactEventEvolution")


# --8<-- [start:fact_events]
class OrderItem(Entity, part_of="Order"):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, required=True)


class Order(Aggregate, fact_events=True):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)
    items = HasMany(OrderItem)
    status: String(default="draft")
    total: Float(default=0.0)
    currency: String(default="USD")  # New field


# --8<-- [end:fact_events]

domain.init()
