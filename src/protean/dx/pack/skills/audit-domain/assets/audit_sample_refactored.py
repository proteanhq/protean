"""Define the order domain of audit_sample_codebase.py with its problems fixed."""

from protean import Domain, current_domain, handle, invariant
from protean.fields import (
    Decimal,
    HasMany,
    Identifier,
    Integer,
    List,
    String,
    ValueObject,
)

domain = Domain()

# Handle events and commands in this process. OrderPlaced reaches its handler
# at the commit of the order's unit of work. ReserveStock reaches its handler as
# soon as it is issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.value_object
class Money:
    amount = Decimal(precision=19, scale=4, required=True)
    currency = String(max_length=3, default="USD")

    def multiply(self, factor: int) -> "Money":
        return Money(amount=self.amount * factor, currency=self.currency)


@domain.entity(part_of="Order")
class LineItem:
    product_id = String(required=True)
    quantity = Integer(required=True, min_value=1)
    unit_price = ValueObject(Money, required=True)


@domain.event(part_of="Order")
class OrderPlaced:
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)
    total_amount = Decimal(precision=19, scale=4, required=True)


@domain.aggregate
class Order:
    customer_id = String(required=True)
    items = HasMany(LineItem)
    total = ValueObject(Money)
    status = String(default="DRAFT")

    def place(self, product_id: str, quantity: int, unit_price: Money) -> None:
        line_item = LineItem(
            product_id=product_id,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.add_items(line_item)
        self.total = unit_price.multiply(quantity)
        self.status = "PLACED"

        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                product_id=product_id,
                quantity=quantity,
                total_amount=self.total.amount,
            )
        )

    @invariant.post
    def order_total_must_not_exceed_maximum(self):
        if self.total and self.total.amount > 50000:
            from protean.exceptions import ValidationError

            raise ValidationError({"total": ["Order total cannot exceed $50,000"]})


@domain.aggregate
class Inventory:
    """Stock for one product, and the orders that have reserved some of it."""

    product_id = String(required=True, identifier=True)
    quantity_available = Integer(default=0)
    reserved_order_ids = List(content_type=String)

    def reserve(self, order_id: str, quantity: int) -> None:
        if self.quantity_available < quantity:
            from protean.exceptions import ValidationError

            raise ValidationError({"quantity": ["Insufficient stock"]})
        self.quantity_available -= quantity
        self.reserved_order_ids = [*self.reserved_order_ids, order_id]


@domain.command(part_of="Order")
class PlaceOrder:
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)
    unit_price = Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Inventory")
class ReserveStock:
    """A request to reserve stock for one placed order."""

    order_id = Identifier(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order(customer_id=command.customer_id)
        price = Money(amount=command.unit_price)
        order.place(
            product_id=command.product_id,
            quantity=command.quantity,
            unit_price=price,
        )
        current_domain.repository_for(Order).add(order)


@domain.command_handler(part_of=Inventory)
class InventoryCommandHandler:
    @handle(ReserveStock)
    def reserve_stock(self, command: ReserveStock) -> None:
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)
        if command.order_id in inventory.reserved_order_ids:
            # OrderEventsHandler issues ReserveStock again for a redelivered
            # OrderPlaced. A second reservation would lower the stock twice.
            return
        inventory.reserve(command.order_id, command.quantity)
        repo.add(inventory)


@domain.event_handler(part_of=Order)
class OrderEventsHandler:
    """Asks Inventory to reserve stock when an Order is placed."""

    @handle(OrderPlaced)
    def reserve_inventory(self, event: OrderPlaced) -> None:
        current_domain.process(
            ReserveStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )


if __name__ == "__main__":
    domain.init(traverse=False)
    with domain.domain_context():
        domain.repository_for(Inventory).add(
            Inventory(product_id="PROD-001", quantity_available=10)
        )
        domain.process(
            PlaceOrder(
                customer_id="CUST-001",
                product_id="PROD-001",
                quantity=2,
                unit_price=29.99,
            ),
        )
