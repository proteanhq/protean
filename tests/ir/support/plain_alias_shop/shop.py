"""Aliases of an Enum, a ``StrEnum``, a value object and ``str``."""

from enum import Enum, StrEnum

from protean import Aggregate, Domain, ValueObject

domain = Domain(name="PlainAliasShop")


class Status(Enum):
    OPEN = "open"


class Channel(StrEnum):
    WEB = "web"


class Address(ValueObject):
    city: str


StatusAlias = Status
ChannelAlias = Channel
AddressAlias = Address
CustomerId = str


# The alias of ``str`` is then the only warning, so it alone sets the exit code.
class Order(Aggregate, suppress_checks=["AGGREGATE_WITHOUT_COMMAND_HANDLER"]):
    status: StatusAlias
    channel: ChannelAlias
    address: AddressAlias
    customer_id: CustomerId
