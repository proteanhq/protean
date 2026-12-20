from decimal import Decimal as Money
from typing import TYPE_CHECKING

from protean import Aggregate, fields

if TYPE_CHECKING:
    from datetime import date  # noqa: F401

Money = float  # noqa: F811


class Person(Aggregate):
    born = fields.Date(required=True)
    salary = fields.Decimal(required=True)
