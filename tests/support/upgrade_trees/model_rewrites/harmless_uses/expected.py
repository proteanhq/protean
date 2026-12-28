# isort: skip_file
from typing import get_type_hints

import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.fields import field
from protean.utils.reflection import fields

d = Domain()


class Address(ValueObject):
    city: str | None = None

    def moved(self, other: "Address") -> "Address":
        return Address(city=other.city)


Home = Address


class Customer(Aggregate):
    home: Address | None = None
    past: list[Address] = field(default_factory=list)

    def move(self, home: Address) -> None:
        assert isinstance(home, Address)
        self.home = Address(city=home.city)


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    home_city = sa.Column("town")


HINTS = get_type_hints(Address)
FIELDS = fields(Address)
