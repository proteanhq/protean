"""Elements whose fields the rule leaves out."""

from protean import Aggregate
from protean.fields import field
from tests.ir.support.plain_alias_domain.types import (
    AddressAlias,
    AddressList,
    ChannelAlias,
    CustomerId,
    GuardedId,
    PointAlias,
    RegionId,
    StatusAlias,
)
from tests.ir.support.plain_alias_outside import AccountId


def point_text(point: PointAlias) -> str:
    return point.text


class RegionOrder(Aggregate):
    region_id: RegionId


class KeyOrder(Aggregate):
    counts: dict[CustomerId, int]


class AccountOrder(Aggregate):
    account_id: AccountId


class GuardedOrder(Aggregate):
    guarded_id: GuardedId


class StatusOrder(Aggregate):
    status: StatusAlias
    channel: ChannelAlias


class AddressOrder(Aggregate):
    address: AddressAlias
    addresses: list[AddressAlias]
    others: AddressList


class PointOrder(Aggregate):
    point: PointAlias = field(converter=PointAlias, serializer=point_text)
