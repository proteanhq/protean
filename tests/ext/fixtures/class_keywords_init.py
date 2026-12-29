"""Fixture: a class-form element gets an ``__init__`` and an ``id``.

An abstract element, or one with ``auto_add_id_field=False``, gets no ``id``.
"""

from collections.abc import Callable

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain(__file__, "TestDomain")


class Order(Aggregate):
    name: str | None = None
    qty: int | None = None


order = Order(id="x", name="a", qty=1)
reveal_type(order.id)  # E: Revealed type is "builtins.str"


class Base(Aggregate, abstract=True):
    name: str | None = None


class Account(Base):
    id: int = field(identifier=True)  # No [assignment]: the abstract base has no id


account = Account(id=1, name="a")
reveal_type(account.id)  # E: Revealed type is "builtins.int"


class Invoice(Aggregate):
    count: int


Invoice(count="bad")  # E: Argument "count" to "Invoice" has incompatible type "str"


def logged(func: Callable[..., None]) -> Callable[..., None]:
    return func


class Cart(Aggregate):
    name: str | None = None

    @logged
    def __init__(self, size: int) -> None: ...


Cart(size=1)  # No [call-arg]: the decorated __init__ is the constructor


class Note(Aggregate, auto_add_id_field=False):
    code: str = field(identifier=True, max_length=50)


Note(id="x", code="a")  # E: Unexpected keyword argument "id" for "Note"


# The class keywords also count on a class that carries a decorator.
@domain.aggregate
class Memo(Aggregate, auto_add_id_field=False):
    text: str | None = None


memo = Memo(text="a")
reveal_type(memo.id)  # E: Revealed type is "Any"
Memo(id="x", text="a")  # E: Unexpected keyword argument "id" for "Memo"


@domain.aggregate
class Draft(Aggregate, abstract=True):
    text: str | None = None


def read_id(draft: Draft) -> None:
    reveal_type(draft.id)  # E: Revealed type is "Any"


# ``Receipt`` inherits a generated ``__init__``, so the plugin writes its own.
@domain.aggregate
class Receipt(Base, auto_add_id_field=False):
    total: int | None = None


receipt = Receipt(name="a", total=1)
reveal_type(receipt.id)  # E: Revealed type is "Any"
Receipt(id="x", name="a", total=1)  # E: Unexpected keyword argument "id"
