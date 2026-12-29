"""An entity in the annotation form, whose types come from other modules."""

import datetime as dt
import os.path
import uuid
from decimal import Decimal as Money
from typing import Any

import kinds
import pydantic
from pydantic import VERSION

from protean import Aggregate, Domain, Entity
from protean.fields import field

d = Domain(name="shop")
type Label = str
FIRST = "first"


class Order(Aggregate, domain=d):
    lines: list["Line"] = field(default_factory=list)


class Line(Entity, domain=d, part_of=Order):
    number: str = field(identifier=True, max_length=9)
    day: dt.date | None = None
    amount: Money = Money("1.5")
    owner: uuid.UUID | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    mode: str = field(choices=["a", "b"], default="a")
    size: kinds.Size = kinds.Size.SMALL
    label: "Label | None" = None
    order_name: str = field(default=FIRST, max_length=20)
    version: str = pydantic.VERSION
    release: str = VERSION
    root: str = os.path.sep
    made: str = field(default_factory=lambda: str(len(FIRST)))
