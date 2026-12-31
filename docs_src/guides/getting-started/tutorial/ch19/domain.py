# --8<-- [start:full]
import csv

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain
from protean.utils.processing import Priority, processing_priority

domain = Domain(name="bookshelf")


type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: float = 0.0
    description: str | None = None


class AddBook(Command, part_of=Book):
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price_amount: float
    description: str | None = None


class BookAdded(Event, part_of=Book):
    book_id: BookId
    title: str = field(max_length=200)


class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> None:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=command.price_amount,
            description=command.description,
        )
        book.raise_(BookAdded(book_id=book.book_id, title=book.title))
        current_domain.repository_for(Book).add(book)


domain.init()


# --8<-- [start:per_command]
def add_bulk_book() -> None:
    domain.process(
        AddBook(title="...", author="...", price_amount=9.99),
        priority=Priority.BULK,
    )


# --8<-- [end:per_command]
# --8<-- [start:import_script]
# import_vintage_press.py
def import_catalog(csv_path: str):
    """Import the Vintage Press catalog with BULK priority."""
    with domain.domain_context(), processing_priority(Priority.BULK):
        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 1):
                domain.process(
                    AddBook(
                        title=row["title"],
                        author=row["author"],
                        isbn=row.get("isbn", ""),
                        price_amount=float(row["price"]),
                    )
                )
                if i % 10000 == 0:
                    print(f"Progress: {i:,} books imported...")

        print(f"Import complete: {i:,} books imported with BULK priority.")


if __name__ == "__main__":
    import sys

    import_catalog(sys.argv[1])
# --8<-- [end:import_script]
# --8<-- [end:full]
