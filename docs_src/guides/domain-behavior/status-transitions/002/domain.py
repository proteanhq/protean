from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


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
        },
        default=OrderStatus.DRAFT,
    )
    amount: float | None = None


# --8<-- [end:transitions]


# --8<-- [start:direct]
def place_then_ship():
    order = Order()  # status = OrderStatus.DRAFT
    order.status = OrderStatus.PLACED  # OK: DRAFT → PLACED is allowed
    # ValidationError: PLACED → SHIPPED is not allowed
    order.status = OrderStatus.SHIPPED


# --8<-- [end:direct]


# --8<-- [start:reentry]
def reenter_draft():
    order = Order()  # status = OrderStatus.DRAFT
    # ValidationError: DRAFT is not in DRAFT's target list
    order.status = OrderStatus.DRAFT


# --8<-- [end:reentry]


# --8<-- [start:initialization]
def create_orders():
    draft = Order()  # status = OrderStatus.DRAFT (via default): OK
    placed = Order(status=OrderStatus.PLACED)  # Also OK: initial assignment
    return draft, placed


# --8<-- [end:initialization]


# --8<-- [start:atomic_valid]
from protean import atomic_change


def place_with_amount():
    order = Order()  # status = OrderStatus.DRAFT

    with atomic_change(order):
        order.status = OrderStatus.PLACED
        order.amount = 100.0
    # On exit: validates DRAFT → PLACED: OK

    return order


# --8<-- [end:atomic_valid]


# --8<-- [start:atomic_invalid]
def place_and_confirm(order):
    with atomic_change(order):
        order.status = OrderStatus.PLACED  # DRAFT → PLACED (valid step)
        order.status = OrderStatus.CONFIRMED  # PLACED → CONFIRMED (valid step)
    # On exit: validates DRAFT → CONFIRMED: not in DRAFT's allowed list → ValidationError


# --8<-- [end:atomic_invalid]


# --8<-- [start:can_transition]
def show_moves(order):
    print(order.can_transition_to("status", OrderStatus.SHIPPED))  # False
    print(order.can_transition_to("status", OrderStatus.PLACED))  # True


# --8<-- [end:can_transition]

domain.init()
