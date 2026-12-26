"""Aliases of an Enum, a ``StrEnum``, a value object and ``str``."""

from enum import Enum, StrEnum

from protean import Domain

domain = Domain(name="PlainAliasShop")


class Status(Enum):
    OPEN = "open"


class Channel(StrEnum):
    WEB = "web"


@domain.value_object
class Address:
    city: str


StatusAlias = Status
ChannelAlias = Channel
AddressAlias = Address
CustomerId = str


@domain.aggregate
class Order:
    status: StatusAlias
    channel: ChannelAlias
    address: AddressAlias
    customer_id: CustomerId
