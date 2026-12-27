"""Fixture: @domain.projection adds ``id: str`` only when the projection declares no identifier and is not abstract.

Any other projection reads the ``id: Any`` of ``BaseProjection``.
"""

from protean.domain import Domain
from protean.fields import Identifier, field

domain = Domain(__file__, "TestDomain")


@domain.projection
class Summary:
    name: str = field()


@domain.projection
class Book:
    isbn: str = field(identifier=True, max_length=13)


@domain.projection(abstract=True)
class Base:
    age: int = field()


summary = Summary(name="x")
reveal_type(summary.id)  # E: Revealed type is "builtins.str"
book = Book(isbn="9780134494166")
reveal_type(book.id)  # E: Revealed type is "Any"
Book(isbn="9780134494166", id="extra")  # E: Unexpected keyword argument "id"
reveal_type(Base.id)  # E: Revealed type is "Any"


@domain.projection
class Shelf:
    code: Identifier(identifier=True)


shelf = Shelf(code="1")
reveal_type(shelf.id)  # E: Revealed type is "Any"
Shelf(code="1", id="extra")  # E: Unexpected keyword argument "id"  [call-arg]
