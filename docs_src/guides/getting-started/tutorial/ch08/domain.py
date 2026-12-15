from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


# --8<-- [start:indexes]
from protean import Index


class Book(
    Aggregate,
    indexes=[
        Index("isbn", unique=True),
        Index("category"),
    ],
):
    isbn: String(max_length=20, required=True)
    title: String(max_length=255, required=True)
    category: String(max_length=64)


# --8<-- [end:indexes]
domain.init()
