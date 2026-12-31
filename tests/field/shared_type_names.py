"""The shared types that ``late_shared_types.build_module`` runs above or below its classes."""

from datetime import datetime
from datetime import time as PlainTime
from datetime import timedelta as PlainDuration
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from typing import Annotated

from protean import Entity, ValueObject
from protean.fields import auto, field


class Color(Enum):
    RED = "red"


class Geo(ValueObject):
    lat: float


class Part(Entity, part_of="Slot"):
    label: str = "part"


class Tab(Entity, part_of="Slot"):
    """Holds the name of the link to an owner called ``Slot``."""

    slot_id: str


LateInt = int

type Opens = PlainTime
type Grace = PlainDuration
type Price = Decimal
type Moment = datetime
type Count = int
type Flag = bool
type Name = str
type Shade = Color
type Place = Geo
type Inner = PlainTime
type Outer = Inner
type Names = list[Name]
type Piece = Part
type Linked = Tab
type Pieces = list[Part]
type Quoted = list["Geo"]
type Many[T] = list[T]
type Email = Annotated[str, field(max_length=8)]
type WorkEmail = Email
type Tight = Annotated[Email, field(description="Tight")]
type Key = Annotated[str, auto()]
type Broken = Missing  # noqa: F821
type Ratio = Fraction
type Recursive = Recursive
type NoMember = Color.BLUE
type Failing = 1 / 0
