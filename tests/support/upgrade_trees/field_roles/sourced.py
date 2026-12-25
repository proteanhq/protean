from protean import Aggregate, Domain, Entity
from protean.core.aggregate import BaseAggregate
from protean.fields import DateTime

domain = Domain(name="Sourced")


class Account(BaseAggregate):
    placed_at = DateTime(auto_now_add=True)


domain.register(Account, is_event_sourced=True)


@domain.aggregate(is_event_sourced=False)
class Ledger:
    placed_at = DateTime(auto_now_add=True)


class Order(Aggregate, event_sourced=True):
    placed_at = DateTime(auto_now_add=True)


@domain.entity(part_of=Account)
class Transfer:
    updated_at = DateTime(auto_now=True)


@domain.entity(part_of="Order")
class Line:
    updated_at = DateTime(auto_now=True)


class Discount(Entity, part_of=Line):
    updated_at = DateTime(auto_now=True)


@domain.entity(part_of=Ledger)
class Entry:
    updated_at = DateTime(auto_now=True)


class Loop(Entity, part_of="Loop"):
    updated_at = DateTime(auto_now=True)


class Lost(Entity, part_of="Missing"):
    updated_at = DateTime(auto_now=True)
