from typing import Any

from protean import Aggregate, Command, CommandHandler, Domain, Entity, Event, handle

# --8<-- [start:model_imports]
from protean.exceptions import ValidationError

# --8<-- [end:model_imports]
from protean.fields import auto, field
from protean.utils.globals import g

domain = Domain(name="SaasApp")


# --- Event enrichers ---


@domain.event_enricher
def enrich_event_with_tenant(event, aggregate):
    """Inject tenant context into every domain event."""
    return {
        "tenant_id": getattr(g, "tenant_id", None),
    }


@domain.event_enricher
def enrich_event_with_audit(event, aggregate):
    """Inject user and request context for audit trails."""
    return {
        "user_id": getattr(g, "user_id", None),
        "request_id": getattr(g, "request_id", None),
    }


# --- Command enrichers ---


@domain.command_enricher
def enrich_command_with_tenant(command):
    """Inject tenant context into every command."""
    return {
        "tenant_id": getattr(g, "tenant_id", None),
    }


@domain.command_enricher
def enrich_command_with_audit(command):
    """Inject user and request context into every command."""
    return {
        "user_id": getattr(g, "user_id", None),
        "request_id": getattr(g, "request_id", None),
    }


# --8<-- [start:model]
class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
    price: float


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    status: str = "draft"
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    total: float = 0.0

    def add_item(self, product_id: str, quantity: int, price: float) -> None:
        self.items.append(
            OrderItem(product_id=product_id, quantity=quantity, price=price)
        )

    def place(self) -> None:
        """Place the order and emit a domain event."""
        self._validate_can_place()
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                items=[item.to_dict() for item in self.items],
                total=self.total,
            )
        )

    def _validate_can_place(self) -> None:
        if not self.items:
            raise ValidationError({"items": ["An order needs at least one item"]})


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float | None = None
    # No tenant_id, no user_id, no request_id.
    # Enrichers handle that.


# --8<-- [end:model]


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        pass


domain.init()
