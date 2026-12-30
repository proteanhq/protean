from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


# --8<-- [start:indexes]
from protean import Index

type BookId = str


class Book(
    Aggregate,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    book_id: BookId = auto(identifier=True)
    # --8<-- [end:indexes]
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: float = 0.0
    description: str | None = None


domain.init()
