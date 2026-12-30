from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto

domain = Domain(name="EventHandlerProcessesCommand")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)

    def place(self, product_id: str, quantity: int) -> None:
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                product_id=product_id,
                quantity=quantity,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    product_id: str
    quantity: int


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    available: int = 0
    reserved: int = 0

    def reserve(self, quantity: int) -> None:
        if quantity <= 0:
            raise ValidationError({"quantity": ["Quantity must be greater than zero"]})
        if quantity > self.available:
            raise ValidationError(
                {"quantity": [f"Only {self.available} units of {self.product_id} left"]}
            )

        self.available -= quantity
        self.reserved += quantity


class ReserveInventory(Command, part_of=Inventory):
    product_id: str
    quantity: int
    order_id: OrderId


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReserveInventory)
    def reserve_inventory(self, command: ReserveInventory):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)
        inventory.reserve(command.quantity)
        repo.add(inventory)


# --8<-- [start:event_handler]


class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        current_domain.process(
            ReserveInventory(
                product_id=event.product_id,
                quantity=event.quantity,
                order_id=event.order_id,
            )
        )


# --8<-- [end:event_handler]

domain.init()
