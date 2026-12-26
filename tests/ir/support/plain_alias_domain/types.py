"""Plain aliases, type statements and other names that fields use as types."""

import enum
from typing import Annotated, Any, Literal, NewType, Optional, TypeAlias

from protean import ValueObject
from protean.fields import field

CustomerId = str
ProductId: TypeAlias = str  # noqa: UP040 - the rule reports this form
MaybeCode = Optional[str]  # noqa: UP045 - the rule reports this form
BaseId = str
DerivedId = BaseId
Payload = dict[str, Any]
Items = list[Any]
Codes = list[str]

type RegionId = str

Anything = Any
WarehouseId = NewType("WarehouseId", str)
ShortCode = Annotated[str, field(max_length=5)]
Direction = Literal["in", "out"]
QuotedId = "str"

if True:
    GuardedId = str


class Status(enum.Enum):
    OPEN = "open"


class Channel(enum.StrEnum):
    WEB = "web"


class Address(ValueObject):
    city: str


class Point:
    """A custom class that a field stores as text."""

    def __init__(self, text: str) -> None:
        self.text = text


StatusAlias = Status
ChannelAlias = Channel
AddressAlias = Address
AddressList = list[Address]
PointAlias = Point
