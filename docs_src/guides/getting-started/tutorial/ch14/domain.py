# --8<-- [start:full]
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


# --8<-- [start:restock_command]
class RestockInventory(Command, part_of=Inventory):
    book_id: Identifier(required=True)
    quantity: Integer(required=True)


# --8<-- [end:restock_command]


# --8<-- [start:restock_handler]
class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(RestockInventory)
    def restock(self, command: RestockInventory) -> None:
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(book_id=command.book_id)
        inventory.adjust_stock(command.quantity)
        repo.add(inventory)


# --8<-- [end:restock_handler]


# --8<-- [start:subscriber]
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


# --8<-- [end:subscriber]


domain.init()


# --8<-- [start:tests]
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


# --8<-- [end:tests]
# --8<-- [end:full]
