from protean import Aggregate, Domain
from protean.fields import Float, String, Text

domain = Domain()


# --8<-- [start:indexes]
from protean import Index


class Book(
    Aggregate,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    # --8<-- [end:indexes]
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price: Float(default=0.0)
    description: Text()


domain.init()
