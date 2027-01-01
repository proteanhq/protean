# --8<-- [start:full]
from enum import Enum

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    EventHandler,
    ValueObject,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain()

domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


# --8<-- [start:book_aggregate]
type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None

    def add_to_catalog(self):
        """Raise a BookAdded event to notify the rest of the system."""
        self.raise_(
            BookAdded(
                book_id=self.book_id,
                title=self.title,
                author=self.author,
                price_amount=self.price.amount if self.price else 0,
            )
        )


# --8<-- [end:book_aggregate]


# --8<-- [start:book_event]
class BookAdded(Event, part_of=Book):
    book_id: BookId
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price_amount: float | None = None


# --8<-- [end:book_event]


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"


# --8<-- [start:order_aggregate]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    status: OrderStatus = OrderStatus.PENDING
    items: list["OrderItem"] = field(default_factory=list)

    def confirm(self):
        self.status = OrderStatus.CONFIRMED
        self.raise_(
            OrderConfirmed(order_id=self.order_id, customer_name=self.customer_name)
        )

    def ship(self):
        self.status = OrderStatus.SHIPPED
        self.raise_(
            OrderShipped(order_id=self.order_id, customer_name=self.customer_name)
        )


# --8<-- [end:order_aggregate]


type OrderItemId = str


class OrderItem(Entity, part_of=Order):
    order_item_id: OrderItemId = auto(identifier=True)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price: Money


# --8<-- [start:order_events]
class OrderConfirmed(Event, part_of=Order):
    order_id: OrderId
    customer_name: str = field(max_length=150)


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
    customer_name: str = field(max_length=150)


# --8<-- [end:order_events]


# --8<-- [start:inventory]
type InventoryId = str


class Inventory(Aggregate):
    inventory_id: InventoryId = auto(identifier=True)
    book_id: BookId
    title: str = field(max_length=200)
    quantity: int = 0

    def adjust_stock(self, amount: int):
        self.quantity += amount


# --8<-- [end:inventory]


# --8<-- [start:book_event_handler]
class BookEventHandler(EventHandler, part_of=Book):
    @handle(BookAdded)
    def on_book_added(self, event: BookAdded):
        """When a book is added to the catalog, create an inventory record."""
        inventory = Inventory(
            book_id=event.book_id,
            title=event.title,
            quantity=10,  # Start with 10 copies
        )
        current_domain.repository_for(Inventory).add(inventory)
        print(f"  [Inventory] Stocked 10 copies of '{event.title}'")


# --8<-- [end:book_event_handler]


# --8<-- [start:order_event_handler]
class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderConfirmed)
    def on_order_confirmed(self, event: OrderConfirmed):
        print(
            f"  [Notification] Order {event.order_id} confirmed for {event.customer_name}"
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        print(
            f"  [Notification] Order {event.order_id} shipped to {event.customer_name}"
        )


# --8<-- [end:order_event_handler]


# --8<-- [start:commands]
class AddBook(Command, part_of=Book):
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price_amount: float
    description: str | None = None


class PlaceOrder(Command, part_of=Order):
    customer_name: str = field(max_length=150)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price_amount: float


class ConfirmOrder(Command, part_of=Order):
    order_id: OrderId


class ShipOrder(Command, part_of=Order):
    order_id: OrderId


# --8<-- [end:commands]


# --8<-- [start:command_handlers]
# --8<-- [start:book_command_handler]
class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> str:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=Money(amount=command.price_amount),
            description=command.description,
        )
        book.add_to_catalog()
        current_domain.repository_for(Book).add(book)
        return book.book_id


# --8<-- [end:book_command_handler]


# --8<-- [start:order_command_handler]
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        order = Order(
            customer_name=command.customer_name,
            items=[
                OrderItem(
                    book_title=command.book_title,
                    quantity=command.quantity,
                    unit_price=Money(amount=command.unit_price_amount),
                ),
            ],
        )
        current_domain.repository_for(Order).add(order)
        return order.order_id

    @handle(ConfirmOrder)
    def confirm_order(self, command: ConfirmOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.confirm()
        repo.add(order)

    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship()
        repo.add(order)


# --8<-- [end:order_command_handler]
# --8<-- [end:command_handlers]


domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    with domain.domain_context():
        # Add a book — BookAdded event triggers inventory creation
        print("Adding book to catalog...")
        book_id = domain.process(
            AddBook(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price_amount=12.99,
            )
        )

        # Verify inventory was created by the event handler
        inventories = current_domain.repository_for(Inventory).query.all()
        assert inventories.total == 1
        inv = inventories.items[0]
        print(f"  Inventory: {inv.title}, qty={inv.quantity}")

        # Place an order — through the command pipeline
        print("\nPlacing an order...")
        order_id = domain.process(
            PlaceOrder(
                customer_name="Alice Johnson",
                book_title="The Great Gatsby",
                quantity=2,
                unit_price_amount=12.99,
            )
        )
        # process() returns None when Protean defers the command
        assert order_id is not None

        # Confirm the order — triggers OrderConfirmed event
        print("Confirming order...")
        domain.process(ConfirmOrder(order_id=order_id))

        # Ship the order — triggers OrderShipped event
        print("Shipping order...")
        domain.process(ShipOrder(order_id=order_id))

        # Verify final state
        order = current_domain.repository_for(Order).get(order_id)
        assert order.status is OrderStatus.SHIPPED
        assert len(order.items) == 1

        print("\nAll checks passed!")
# --8<-- [end:usage]
# --8<-- [end:full]
