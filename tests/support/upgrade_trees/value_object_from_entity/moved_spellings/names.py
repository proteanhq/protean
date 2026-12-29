"""Entities whose field statements change meaning or stop parsing when copied as plain text.

Each constant has one field that reads it, so a missing import fails that field.
"""

import builtins as b
from builtins import bytes as Raw
from builtins import str as Text

import kinds

from protean import Aggregate, Domain, Entity
from protean.fields import field

d = Domain(name="shop")
FIRST = "first"
SECOND = "second"
THIRD = "third"


class Order(Aggregate, domain=d):
    lines: list["Line"] = field(default_factory=list)
    tags: list["Tag"] = field(default_factory=list)


# fmt: off
class Line(Entity, domain=d, part_of=Order):
    number: str = field(identifier=True, max_length=9)
    sizes: 'dict[str, "kinds.Size"] | None' = None
    label: (str |
        None) = None
    limit: int = (kinds.LIMIT
        + 1)
    total: int = field(default_factory=lambda TOP=kinds.TOP, FIRST=FIRST: TOP + len(FIRST))
    letters: list[str] = field(default_factory=lambda: [SECOND.upper() for SECOND in SECOND])
    nested: list[str] = field(default_factory=lambda: [y for x in [THIRD] for y in x if (n := y)])
    text: Text = Text(1)
    code: b.str = b.str(1)
    raw: Raw = b"1"


class Tag(Entity, domain=d, part_of=Order):
    name: str = field(identifier=True, max_length=9)
    sizes: 'list["kinds.Size"]' = field(unique=True)
    size: (kinds
        .Size) = field(unique=True)
# fmt: on
