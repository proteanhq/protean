from protean import Aggregate, Command, CommandHandler, Entity, Event, handle
from protean.exceptions import ValidationError
from protean.fields import Auto, Float, HasMany, Identifier, Integer, List, String

# isort: split

# domain.py -- Domain initialization with enrichers

from protean import Domain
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
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    price: Float(required=True)


class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)
    status: String(default="draft")
    items: HasMany(OrderItem)
    total: Float(default=0.0)

    def add_item(self, product_id: str, quantity: int, price: float) -> None:
        self.add_items(OrderItem(product_id=product_id, quantity=quantity, price=price))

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
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(required=True)
    total: Float()
    # No tenant_id, no user_id, no request_id.
    # Enrichers handle that.


# --8<-- [end:model]


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        pass


domain.init()
