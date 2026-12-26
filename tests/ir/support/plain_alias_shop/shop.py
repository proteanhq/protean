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


# The alias of ``str`` is then the only warning, so it alone sets the exit code.
@domain.aggregate(suppress_checks=["AGGREGATE_WITHOUT_COMMAND_HANDLER"])
class Order:
    status: StatusAlias
    channel: ChannelAlias
    address: AddressAlias
    customer_id: CustomerId
