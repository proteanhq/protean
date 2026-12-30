# --8<-- [start:full]
from protean import Aggregate, Command, CommandHandler, Domain, ValueObject, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain()

domain.config["command_processing"] = "sync"


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None


# --8<-- [start:command]
class AddBook(Command, part_of=Book):
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price_amount: float
    price_currency: str = field(max_length=3, default="USD")
    description: str | None = None


# --8<-- [end:command]


# --8<-- [start:handler]
class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> str:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=Money(
                amount=command.price_amount,
                currency=command.price_currency,
            ),
            description=command.description,
        )
        current_domain.repository_for(Book).add(book)
        return book.book_id


# --8<-- [end:handler]


domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    with domain.domain_context():
        # Process a command to add a book
        book_id = domain.process(
            AddBook(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price_amount=12.99,
                description="A story of the mysteriously wealthy Jay Gatsby.",
            )
        )
        print(f"Book added with ID: {book_id}")

        # The book is now in the repository
        book = current_domain.repository_for(Book).get(book_id)
        print(f"Retrieved: {book.title} by {book.author}")
        print(f"Price: ${book.price.amount} {book.price.currency}")

        # Add another book
        book_id_2 = domain.process(
            AddBook(
                title="Brave New World",
                author="Aldous Huxley",
                isbn="9780060850524",
                price_amount=14.99,
                description="A dystopian novel set in a futuristic World State.",
            )
        )

        # Verify both books exist
        all_books = current_domain.repository_for(Book).query.all()
        print(f"\nTotal books: {all_books.total}")
        for b in all_books.items:
            print(f"  - {b.title}")

        # Verify
        assert all_books.total == 2
        print("\nAll checks passed!")
# --8<-- [end:usage]
# --8<-- [end:full]
