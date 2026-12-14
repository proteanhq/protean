"""Fixture: a class-form element gets an ``__init__`` and an ``id``.

An abstract element, or one with ``auto_add_id_field=False``, gets no ``id``.
"""

from collections.abc import Callable

from protean import Aggregate
from protean.fields import Integer, String


class Order(Aggregate):
    name: String()
    qty = Integer()


order = Order(id="x", name="a", qty=1)
reveal_type(order.id)  # E: Revealed type is "builtins.str"


class Base(Aggregate, abstract=True):
    name = String()


class Account(Base):
    id = Integer(identifier=True)  # No [assignment]: the abstract base has no id


account = Account(id=1, name="a")
reveal_type(account.id)  # E: Revealed type is "builtins.int"


class Invoice(Aggregate):
    count: int


Invoice(count="bad")  # E: Argument "count" to "Invoice" has incompatible type "str"


def logged(func: Callable[..., None]) -> Callable[..., None]:
    return func


class Cart(Aggregate):
    name = String()

    @logged
    def __init__(self, size: int) -> None: ...


Cart(size=1)  # No [call-arg]: the decorated __init__ is the constructor


class Note(Aggregate, auto_add_id_field=False):
    code = String(identifier=True)


Note(id="x", code="a")  # E: Unexpected keyword argument "id" for "Note"
