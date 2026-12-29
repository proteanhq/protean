# isort: skip_file
from typing import ClassVar

import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.fields import field

d = Domain()


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)

    def label(self) -> str:
        return f"{self.city}"


class Customer(Aggregate):
    kind: ClassVar[str] = "person"
    name: str | None = field(max_length=50, default=None)
    title: str | None = field(max_length=50, default=None)
    home: Address | None = None


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name = sa.Column("kind")
    title = sa.Column("home_label")
