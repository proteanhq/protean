# Chapter 14: Connecting to the Outside World with Subscribers

Bookshelf has partnered with a book distributor (**BookSupply**). BookSupply sends webhook notifications when new books become available or when stock is replenished. These messages arrive on a Redis stream from an external system. We need to consume them and translate them into our domain language.

## Subscribers vs. Event Handlers

|                  | Event Handlers                 | Subscribers                             |
| ---------------- | ------------------------------ | --------------------------------------- |
| **Listens to**   | Internal domain events (typed) | External broker messages (raw dicts)    |
| **Input**        | Typed event objects            | Raw `dict` payloads                     |
| **Purpose**      | React to domain state changes  | Anti-corruption layer for external data |
| **Registration** | `part_of=Aggregate`            | `stream="stream_name"`                  |

Event handlers trust the data because it comes from our own aggregates. Subscribers do **not** trust the data. They validate, translate, and map it into domain operations.

## Defining the Subscriber

Create a new module, `bookshelf/subscribers.py`:

```
# fragment
class BookSupplyWebhookSubscriber(Subscriber, stream="book_supply"):
    """Consumes messages from the BookSupply distributor and translates
    them into domain operations."""

    def __call__(self, payload: dict) -> None:
        event_type = payload.get("event_type")

        if event_type == "new_book_available":
            current_domain.process(
                AddBook(
                    title=payload["title"],
                    author=payload["author"],
                    isbn=payload.get("isbn"),
                    price_amount=payload["price"],
                )
            )

        elif event_type == "stock_replenished":
            current_domain.process(
                RestockInventory(
                    book_id=payload["book_id"],
                    quantity=payload["quantity"],
                )
            )
```

The subscriber listens to the `"book_supply"` stream. When a message arrives, `__call__` receives the raw dict payload. We inspect the `event_type` field and dispatch to the appropriate domain command.

## The RestockInventory Command

We need a new command and handler for restocking. The command goes in `bookshelf/commands.py`:

```
# fragment
class RestockInventory(Command, part_of=Inventory):
    book_id: Identifier(required=True)
    quantity: Integer(required=True)
```

Add the `restock` method to the `InventoryCommandHandler` in `bookshelf/handlers.py`, next to `reserve` from Chapter 13. Do not define a second `InventoryCommandHandler`:

```
# fragment
class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(RestockInventory)
    def restock(self, command: RestockInventory) -> None:
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(book_id=command.book_id)
        inventory.adjust_stock(command.quantity)
        repo.add(inventory)
```

## How It Works

```
External System           Protean
(BookSupply)              (Bookshelf)
     │                        │
     │ webhook POST           │
     │───────────────────►    │
     │                  Redis Stream
     │                  "book_supply"
     │                        │
     │                  ┌─────▼──────┐
     │                  │ Subscriber │
     │                  │ (ACL)      │
     │                  └─────┬──────┘
     │                        │ domain.process(AddBook)
     │                  ┌─────▼──────┐
     │                  │  Command   │
     │                  │  Handler   │
     │                  └────────────┘
```

The subscriber acts as an **anti-corruption layer** (ACL). It prevents external data formats from leaking into the domain. If BookSupply changes their payload format, only the subscriber needs to change.

`book_id` in the message is the book's id. `Inventory` has an id of its own and keeps the book's id in its `book_id` field, so the handler loads the record with `find_by(book_id=...)`.

## Testing the Subscriber

Add the test to a new file, `tests/test_subscribers.py`:

```
# fragment
# tests/test_subscribers.py (example tests)


def test_new_book_available_webhook():
    """External 'new_book_available' message creates a book."""
    subscriber = BookSupplyWebhookSubscriber()
    subscriber(
        {
            "event_type": "new_book_available",
            "title": "War and Peace",
            "author": "Leo Tolstoy",
            "isbn": "9780199232765",
            "price": 18.99,
        }
    )

    # Verify the book was created
    books = current_domain.repository_for(Book).query.all()
    assert books.total >= 1


def test_stock_replenished_webhook():
    """External 'stock_replenished' message restocks the book's inventory."""
    inventory_repo = current_domain.repository_for(Inventory)
    # Chapter 6's BookEventHandler creates this record when a book is added
    inventory = Inventory(book_id="book-42", title="War and Peace", quantity=10)
    inventory_repo.add(inventory)

    subscriber = BookSupplyWebhookSubscriber()
    subscriber(
        {"event_type": "stock_replenished", "book_id": "book-42", "quantity": 15}
    )

    assert inventory_repo.get(inventory.id).quantity == 25
```

## What We Built

- A **`BookSupplyWebhookSubscriber`** that consumes messages from an external system.
- A **`RestockInventory`** command and handler for replenishing stock.
- An **anti-corruption layer** that translates external data into domain operations.

In the next chapter, we will enable fact events so the marketing team can get complete state snapshots for their analytics dashboard.

## Full Source

bookshelf.py after chapter 14

```
from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Float, Identifier, Integer, String
from protean.utils.globals import current_domain

domain = Domain(name="bookshelf")
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price: Float(default=0.0)


class Inventory(Aggregate):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)
    quantity: Integer(default=0)

    def adjust_stock(self, amount: int):
        self.quantity += amount


class AddBook(Command, part_of=Book):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price_amount: Float(required=True)


class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> None:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=command.price_amount,
        )
        current_domain.repository_for(Book).add(book)


class RestockInventory(Command, part_of=Inventory):
    book_id: Identifier(required=True)
    quantity: Integer(required=True)




class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(RestockInventory)
    def restock(self, command: RestockInventory) -> None:
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(book_id=command.book_id)
        inventory.adjust_stock(command.quantity)
        repo.add(inventory)




class BookSupplyWebhookSubscriber(Subscriber, stream="book_supply"):
    """Consumes messages from the BookSupply distributor and translates
    them into domain operations."""

    def __call__(self, payload: dict) -> None:
        event_type = payload.get("event_type")

        if event_type == "new_book_available":
            current_domain.process(
                AddBook(
                    title=payload["title"],
                    author=payload["author"],
                    isbn=payload.get("isbn"),
                    price_amount=payload["price"],
                )
            )

        elif event_type == "stock_replenished":
            current_domain.process(
                RestockInventory(
                    book_id=payload["book_id"],
                    quantity=payload["quantity"],
                )
            )




domain.init()


# tests/test_subscribers.py (example tests)


def test_new_book_available_webhook():
    """External 'new_book_available' message creates a book."""
    subscriber = BookSupplyWebhookSubscriber()
    subscriber(
        {
            "event_type": "new_book_available",
            "title": "War and Peace",
            "author": "Leo Tolstoy",
            "isbn": "9780199232765",
            "price": 18.99,
        }
    )

    # Verify the book was created
    books = current_domain.repository_for(Book).query.all()
    assert books.total >= 1


def test_stock_replenished_webhook():
    """External 'stock_replenished' message restocks the book's inventory."""
    inventory_repo = current_domain.repository_for(Inventory)
    # Chapter 6's BookEventHandler creates this record when a book is added
    inventory = Inventory(book_id="book-42", title="War and Peace", quantity=10)
    inventory_repo.add(inventory)

    subscriber = BookSupplyWebhookSubscriber()
    subscriber(
        {"event_type": "stock_replenished", "book_id": "book-42", "quantity": 15}
    )

    assert inventory_repo.get(inventory.id).quantity == 25
```

## Next

[Chapter 15: Fact Events and the Reporting Pipeline →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/15-fact-events/index.md)
