from uuid import UUID

from protean import Aggregate
from protean.fields import Auto as A
from protean.fields import DateTime, Identifier

KEYS: list[UUID] = []


class Order(Aggregate):
    order_id = A(identifier=True)


class Taken(Aggregate):
    auto = Identifier(identifier=True)


class TakenTime(Aggregate):
    timestamp = DateTime(auto_now=True)


class Kept(Aggregate):
    kept_id = Identifier(identifier=True, identity_type="uuid")
