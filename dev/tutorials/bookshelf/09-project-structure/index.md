# Chapter 9: Structuring the Project

Our `bookshelf.py` file has grown to hundreds of lines, aggregates, value objects, commands, handlers, events, projections, and projectors all in one file. Before we add an API layer and more features, we need a proper project structure.

## Why Restructure Now?

A single file works for learning, but a real application needs separation:

- Commands and handlers grow independently of the domain model.
- Projections and projectors change at a different pace than aggregates.
- An API layer needs clean imports from organized modules.
- Tests mirror the source structure.

## The Target Layout

```
bookshelf/
  __init__.py          # Domain instance
  identities.py        # Identity types
  models.py            # Aggregates, entities, value objects
  commands.py          # Commands
  events.py            # Domain events
  handlers.py          # Command handlers and event handlers
  projections.py       # Projections and projectors
domain.toml            # Configuration
tests/
  conftest.py
  test_commands.py
  test_invariants.py
```

## Creating the Package

### The Domain Instance

`bookshelf/__init__.py` defines the domain instance:

```
# fragment
from protean import Domain

domain = Domain(name="bookshelf")
```

### Identity Types

The identity types of the aggregates and of `OrderItem` go in `bookshelf/identities.py`:

```
# fragment
type BookId = str
type OrderId = str
type OrderItemId = str
type InventoryId = str
```

`models.py` imports `events.py`, and both import identity types, so the types have a module of their own.

### Models

Aggregates, entities, and value objects go in `bookshelf/models.py`:

```
# fragment
from enum import Enum

from bookshelf import domain
from bookshelf.events import (
    BookAdded,
    BookPriceUpdated,
    OrderConfirmed,
    OrderShipped,
)
from bookshelf.identities import BookId, InventoryId, OrderId, OrderItemId
from protean import Aggregate, Entity, Index, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


domain.register(Money)


class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    state: str | None = field(max_length=50, default=None)
    zip_code: str | None = field(max_length=10, default=None)
    country: str = field(max_length=50, default="US")


domain.register(Address)


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"


class Book(
    Aggregate,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None

    def add_to_catalog(self):
        self.raise_(
            BookAdded(
                book_id=self.book_id,
                title=self.title,
                author=self.author,
                price_amount=self.price.amount if self.price else 0,
            )
        )

    def update_price(self, new_price: float):
        self.price = Money(amount=new_price)
        self.raise_(BookPriceUpdated(book_id=self.book_id, new_price=new_price))


domain.register(Book)


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    status: OrderStatus = OrderStatus.PENDING
    items: list["OrderItem"] = field(default_factory=list)

    def add_item(self, book_title: str, quantity: int, unit_price: Money):
        self.items.append(
            OrderItem(book_title=book_title, quantity=quantity, unit_price=unit_price)
        )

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

    @invariant.post
    def order_must_have_items(self):
        if not self.items:
            raise ValidationError(
                {"_entity": ["An order must contain at least one item"]}
            )

    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == OrderStatus.SHIPPED:
            raise ValidationError(
                {"_entity": ["Cannot modify an order that has been shipped"]}
            )


domain.register(Order)


class OrderItem(Entity, part_of=Order):
    order_item_id: OrderItemId = auto(identifier=True)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price: Money


domain.register(OrderItem)


class Inventory(Aggregate):
    inventory_id: InventoryId = auto(identifier=True)
    book_id: BookId
    title: str = field(max_length=200)
    quantity: int = 0

    def adjust_stock(self, amount: int):
        self.quantity += amount


domain.register(Inventory)
```

### Events

Domain events go in `bookshelf/events.py`:

```
# fragment
from bookshelf import domain
from bookshelf.identities import BookId, OrderId
from protean import Event
from protean.fields import field


class BookAdded(Event, part_of="Book"):
    book_id: BookId
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price_amount: float | None = None


domain.register(BookAdded)


class BookPriceUpdated(Event, part_of="Book"):
    book_id: BookId
    new_price: float


domain.register(BookPriceUpdated)


class OrderConfirmed(Event, part_of="Order"):
    order_id: OrderId
    customer_name: str = field(max_length=150)


domain.register(OrderConfirmed)


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    customer_name: str = field(max_length=150)


domain.register(OrderShipped)
```

### Commands

Commands go in `bookshelf/commands.py`:

```
# fragment
from bookshelf import domain
from bookshelf.identities import BookId, OrderId
from bookshelf.models import Book, Order
from protean import Command
from protean.fields import auto, field


class AddBook(Command, part_of=Book):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price_amount: float
    description: str | None = None




domain.register(AddBook)


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price_amount: float


domain.register(PlaceOrder)


class ConfirmOrder(Command, part_of=Order):
    order_id: OrderId


domain.register(ConfirmOrder)


class ShipOrder(Command, part_of=Order):
    order_id: OrderId


domain.register(ShipOrder)
```

### Handlers

Command handlers and event handlers go in `bookshelf/handlers.py`:

```
# fragment
from bookshelf import domain
from bookshelf.commands import AddBook, ConfirmOrder, PlaceOrder, ShipOrder
from bookshelf.events import BookAdded, OrderConfirmed, OrderShipped
from bookshelf.models import Book, Inventory, Money, Order, OrderItem
from protean import CommandHandler, EventHandler, handle
from protean.utils.globals import current_domain


class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> str:
        book = Book(
            book_id=command.book_id,
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=Money(amount=command.price_amount),
            description=command.description,
        )
        book.add_to_catalog()
        current_domain.repository_for(Book).add(book)
        return book.book_id


domain.register(BookCommandHandler)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        order = Order(
            order_id=command.order_id,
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


domain.register(OrderCommandHandler)


class BookEventHandler(EventHandler, part_of=Book):
    @handle(BookAdded)
    def on_book_added(self, event: BookAdded):
        inventory = Inventory(
            book_id=event.book_id,
            title=event.title,
            quantity=10,
        )
        current_domain.repository_for(Inventory).add(inventory)


domain.register(BookEventHandler)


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


domain.register(OrderEventHandler)
```

### Projections

Projections and projectors go in `bookshelf/projections.py`:

```
# fragment
from bookshelf import domain
from bookshelf.events import BookAdded, BookPriceUpdated
from bookshelf.identities import BookId
from bookshelf.models import Book
from protean import Projection, Projector
from protean.core.projector import on
from protean.fields import auto, field
from protean.utils.globals import current_domain


class BookCatalog(Projection):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price: float | None = None
    isbn: str | None = field(max_length=13, default=None)


domain.register(BookCatalog)


class BookCatalogProjector(Projector, projector_for=BookCatalog, aggregates=[Book]):
    @on(BookAdded)
    def on_book_added(self, event: BookAdded):
        catalog_entry = BookCatalog(
            book_id=event.book_id,
            title=event.title,
            author=event.author,
            price=event.price_amount,
            isbn=getattr(event, "isbn", ""),
        )
        current_domain.repository_for(BookCatalog).add(catalog_entry)

    @on(BookPriceUpdated)
    def on_price_updated(self, event: BookPriceUpdated):
        repo = current_domain.repository_for(BookCatalog)
        entry = repo.get(event.book_id)
        entry.price = event.new_price
        repo.add(entry)


domain.register(BookCatalogProjector)
```

### Deleting `bookshelf.py`

The package replaces `bookshelf.py`. Delete the file, so the name `bookshelf` refers only to the package:

```
$ rm bookshelf.py
```

## Domain Auto-Discovery

With a package structure, Protean discovers all domain elements by scanning the package.

`bookshelf/__init__.py` only creates the domain. The process that runs the application calls `init()` once, when it starts. The `protean` commands call it for you. In the next chapter, the API calls it in the function that FastAPI runs at startup, called the lifespan:

```
# fragment
@asynccontextmanager
async def lifespan(app: FastAPI):
    domain.init()  # traverse=True by default: scans bookshelf/ for elements
    try:
        yield
    finally:
        domain.close()
```

`domain.init()` finds every `Aggregate`, `Command`, `Event` and other element class declared in any module of the `bookshelf/` package.

## The Configuration File

Keep `domain.toml` in the project root, next to the `bookshelf/` package. Read the database URL from an environment variable, and add a `[test]` section:

```
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://postgres:postgres@localhost:5432/bookshelf}"

[test]
event_processing = "sync"
command_processing = "sync"

[test.databases.default]
provider = "memory"
```

Protean applies the `[test]` section when the `PROTEAN_ENV` environment variable is `test`. The pytest plugin sets it, so the tests in Chapter 11 use the in-memory database and leave the PostgreSQL tables untouched.

## Using CLI Tools

With a package structure, Protean CLI tools need to know which package defines the domain. Pass the `--domain` flag, or set the `PROTEAN_DOMAIN` environment variable so you don't have to pass `--domain` every time:

```
$ export PROTEAN_DOMAIN=bookshelf
$ protean shell --traverse
```

`protean shell` imports only `bookshelf/__init__.py` unless you pass `--traverse`. With the flag, it imports every module of the package and puts each domain element in the shell's namespace. The `protean db` commands always import every module.

## Recreating the Tables

The package stores the `Book` price as a `Money` value object, and declares `Order`, `OrderItem` and `Inventory`. The chapter 8 `book` table has a single `price` column, and the other tables do not exist yet. Drop the two chapter 8 tables, then create every table:

```
$ docker exec bookshelf-db psql -U postgres -d bookshelf -c "DROP TABLE book, book_catalog;"
DROP TABLE
$ protean db setup --domain bookshelf
Database tables created successfully.
```

## Verifying the Structure

Open the shell:

```
$ protean shell --domain bookshelf --traverse
```

Add a book through the `AddBook` command, then load the book and count the inventory records that the event handler created:

```
>>> book_id = domain.process(
...     AddBook(title="Dune", author="Frank Herbert", price_amount=9.99)
... )
>>> domain.repository_for(Book).get(book_id).title
'Dune'
>>> domain.repository_for(Inventory).query.all().total
1
```

Exit the shell, then delete the test data so Chapter 10 starts with empty tables:

```
$ protean db truncate --domain bookshelf --yes
All table data deleted successfully.
```

## What We Built

- A proper **Python package** with separate modules for identity types, models, commands, events, handlers, and projections.
- **Domain auto-discovery**: `domain.init()` scans the package automatically.
- **CLI integration** with `--domain` and `PROTEAN_DOMAIN`.
- The same functionality as before, but organized for growth.

In the next chapter, we will add a FastAPI web layer to expose our domain through HTTP endpoints.

## Next

[Chapter 10: Exposing the Domain Through an API →](https://docs.proteanhq.com/dev/tutorials/bookshelf/10-api/index.md)
