# isort: skip_file
from typing import get_type_hints

from protean import Domain
from protean.fields import List, String, ValueObject
from protean.utils.reflection import fields

d = Domain()


@d.value_object
class Address:
    city = String(referenced_as="town")

    def moved(self, other: "Address") -> "Address":
        return Address(city=other.city)


Home = Address


@d.aggregate
class Customer:
    home = ValueObject(Address)
    past = List(ValueObject(Address))

    def move(self, home: Address) -> None:
        assert isinstance(home, Address)
        self.home = Address(city=home.city)


HINTS = get_type_hints(Address)
FIELDS = fields(Address)
