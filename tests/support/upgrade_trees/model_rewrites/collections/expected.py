# isort: skip_file
from typing import Any

import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.fields import field

d = Domain()


class Address(ValueObject):
    city: str | None = None
    lines: list[str] = field(default_factory=list)


class Customer(Aggregate):
    tags: list[str] = field(default_factory=list)
    meta: dict[str, Any] | list[Any] = field(default_factory=dict)
    offices: list[Address] = field(default_factory=list)
    home: Address | None = None


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    home_lines = sa.Column("street_lines")
    tags = sa.Column("labels")
    meta = sa.Column("extra")
    offices = sa.Column("branches")
