# --8<-- [start:full]
# --8<-- [start:imports_and_aggregate]
# --8<-- [start:domain_import]
from protean import Aggregate, Domain

# --8<-- [end:domain_import]
from protean.fields import auto, field

# --8<-- [start:domain_instance]
domain = Domain()
# --8<-- [end:domain_instance]


# --8<-- [start:aggregate]
type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: float | None = None


# --8<-- [end:aggregate]
# --8<-- [end:imports_and_aggregate]


# --8<-- [start:create_book]
domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    with domain.domain_context():
        # Create a book
        book = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=12.99,
        )
        print(f"Created: {book.title} by {book.author}")
        print(f"ID: {book.book_id}")
        # --8<-- [end:create_book]

        # Persist it
        repo = domain.repository_for(Book)
        repo.add(book)

        # Retrieve it
        saved_book = repo.get(book.book_id)
        print(f"Retrieved: {saved_book.title} (${saved_book.price})")

        # Verify
        assert saved_book.title == "The Great Gatsby"
        assert saved_book.author == "F. Scott Fitzgerald"
        assert saved_book.price == 12.99
        print("All checks passed!")
# --8<-- [end:usage]
# --8<-- [end:full]
