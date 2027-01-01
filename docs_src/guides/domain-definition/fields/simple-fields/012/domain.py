from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Ordering")


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


# --8<-- [start:transitions]
class Order(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
            # DELIVERED and CANCELLED are terminal: absent from keys
        },
        default=OrderStatus.DRAFT,
    )


# --8<-- [end:transitions]


domain.init()

# --8<-- [start:can_transition_to]
with domain.domain_context():
    order = Order()
    order.status = OrderStatus.PLACED

order.can_transition_to("status", OrderStatus.SHIPPED)  # False
order.can_transition_to("status", OrderStatus.CONFIRMED)  # True
# --8<-- [end:can_transition_to]
