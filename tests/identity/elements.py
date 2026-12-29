from uuid import UUID

from protean import Aggregate, Entity
from protean.fields import auto, field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class LineItem(Entity, part_of="Order"):
    product: str = field(max_length=50)
    quantity: int = 1


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[LineItem] = field(default_factory=list)


class ExplicitIdentity(Aggregate):
    """An aggregate that declares its own UUID identifier.

    The identity tests compare its explicit identifier with an auto-injected one
    under ``identity_type = "uuid"``.
    """

    ref: UUID = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
