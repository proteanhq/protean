# ruff: noqa: F401
import datetime as dt
import decimal
import enum
import typing
import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum, Flag, IntEnum, IntFlag, StrEnum
from enum import Enum as E
from typing import NewType, Protocol, TypedDict, runtime_checkable

import pydantic
import typing_extensions
from pydantic import (
    AfterValidator,
    BeforeValidator,
    HttpUrl,
    PlainSerializer,
    PlainValidator,
    WrapSerializer,
    WrapValidator,
)

from protean import Domain
from protean.fields import Custom, List, String

d = Domain(name="shop")


Channel = typing.Literal["web", "phone"]
ChannelAgain = Channel
type Region = typing.Literal["east", "west"]


class Color:
    def __init__(self, hex: str) -> None:
        self.hex = hex

    def to_dict(self) -> dict[str, str]:
        return {"hex": self.hex}


def parse_color(value: object) -> Color:
    return value if isinstance(value, Color) else Color(str(value))


def dump_color(color: Color) -> str:
    return color.hex


class Status(Enum):
    DRAFT = "draft"
    LIVE = "live"


class Tone(E):
    WARM = "warm"


class Size(IntEnum):
    SMALL = 1


class Grade(StrEnum):
    A = "a"


class Access(Flag):
    READ = 1


class Mode(IntFlag):
    READ = 1


class Named(enum.Enum):
    """An Enum with no members, which another Enum extends."""


class Middle(Named):
    """An Enum with no members, between two others."""


class Deep(Middle):
    ONE = "one"


class Mixed(Enum):
    ONE = "one"
    TWO = 2


class Annotated(Enum):
    ONE: str = "one"
    TWO: int = 2


class Pairs(Enum):
    ONE = (1, 2)


class Shape(TypedDict):
    sides: int


class Square(Shape):
    width: int


class Drawable(Protocol):
    sides: int


@runtime_checkable
class Checkable(Protocol):
    sides: int


class Outside(pydantic.BaseModel):
    pass


Sku = NewType("Sku", str)
Count = int


def parse_with_info(value: object, info: object) -> Color:
    return Color(str(value))


def count_color(color: Color) -> int:
    return len(color.hex)


def parse_status(value: object) -> Status:
    return Status(value)


VALIDATORS = [PlainValidator(parse_color)]

slot = "module"


@d.value_object
class Addr:
    city = String(max_length=50)


def make_addr() -> Addr:
    return Addr(city="Rome")


@d.aggregate
class Shop:
    name = String(max_length=50)


@d.aggregate
class Order:
    slot = "field"


@d.entity(part_of=Order)
class LineItem:
    sku = String(max_length=50)


@d.command(part_of=Order)
class PlaceOrder:
    slot = "command"


@d.event(part_of=Order)
class OrderPlaced:
    slot = "event"


@d.query(part_of="Orders")
class FindOrder:
    slot = "query"


@d.projection
class Orders:
    order_id = String(identifier=True, max_length=50)
