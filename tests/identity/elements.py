from protean import Aggregate, Entity
from protean.fields import Auto, HasMany, Integer, String


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)


class LineItem(Entity, part_of="Order"):
    product: String(max_length=50, required=True)
    quantity: Integer(default=1)


class Order(Aggregate):
    number: String(max_length=20)
    items = HasMany(LineItem)


class ExplicitIdentity(Aggregate):
    """An aggregate that declares its own UUID identifier.

    The identity tests compare its explicit identifier with an auto-injected one
    under ``identity_type = "uuid"``.
    """

    ref: Auto(identifier=True, identity_type="uuid")
    name: String(max_length=50)
