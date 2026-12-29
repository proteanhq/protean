from protean import Aggregate, Domain, Entity
from protean.fields import auto, field

domain = Domain(name="FactEventEvolution")


# --8<-- [start:fact_events]
class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)


class Order(Aggregate, fact_events=True):
    order_id: str = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0
    currency: str = "USD"  # New field


# --8<-- [end:fact_events]

domain.init()
