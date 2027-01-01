# --8<-- [start:full]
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
from protean.fields import auto, field

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


type OrderId = str
type InventoryId = str


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    book_id: str
    quantity: int
    total_amount: int


class ReduceStock(Command, part_of="Inventory"):
    order_id: OrderId
    book_id: str
    quantity: int


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    book_id: str
    quantity: int
    total_amount: int
    status: str = field(choices=["PENDING", "SHIPPED", "DELIVERED"], default="PENDING")

    def ship_order(self):
        self.status = "SHIPPED"

        self.raise_(  # (1)
            OrderShipped(
                order_id=self.order_id,
                book_id=self.book_id,
                quantity=self.quantity,
                total_amount=self.total_amount,
            )
        )


class Inventory(Aggregate):
    inventory_id: InventoryId = auto(identifier=True)
    book_id: str
    in_stock: int
    applied_order_ids: list[OrderId] = field(default_factory=list)

    def reduce_stock(self, order_id: OrderId, quantity: int) -> None:
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class ManageInventory(EventHandler, part_of=Order):  # (2)
    @handle(OrderShipped)
    def reduce_stock_level(self, event: OrderShipped):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                book_id=event.book_id,
                quantity=event.quantity,
            )
        )


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReduceStock)
    def reduce_stock(self, command: ReduceStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(book_id=command.book_id)

        if command.order_id in inventory.applied_order_ids:  # (3)
            return

        inventory.reduce_stock(command.order_id, command.quantity)  # (4)
        repo.add(inventory)


domain.init()
with domain.domain_context():
    # Persist Order
    order = Order(book_id="book-1", quantity=10, total_amount=100)
    domain.repository_for(Order).add(order)

    # Persist Inventory
    inventory = Inventory(book_id="book-1", in_stock=100)
    domain.repository_for(Inventory).add(inventory)

    # Ship Order
    order.ship_order()
    domain.repository_for(Order).add(order)

    # Verify that Inventory Level has been reduced
    stock = domain.repository_for(Inventory).get(inventory.inventory_id)
    print(stock.to_dict())
    assert stock.in_stock == 90

    # A repeated delivery of the same order leaves the stock alone
    domain.process(ReduceStock(order_id=order.order_id, book_id="book-1", quantity=10))
    assert domain.repository_for(Inventory).get(inventory.inventory_id).in_stock == 90
# --8<-- [end:full]
