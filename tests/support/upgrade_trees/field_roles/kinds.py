import vendor
from vendor import VendorBase

import protean
from protean import Aggregate, Domain
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.fields import Auto, DateTime, Identifier, String

domain = Domain(name="Kinds")


@domain.command
class DecoratedCommand:
    key = Identifier(identifier=True)


@domain.event(part_of="Order")
class DecoratedEvent:
    key = Identifier(identifier=True)


@domain.aggregate
class DecoratedAggregate:
    key = Identifier(identifier=True)


class OldBaseCommand(BaseCommand):
    key = Identifier(identifier=True)


class OldBaseEvent(BaseEvent):
    key = Identifier(identifier=True)


class ModuleBase(protean.Command):
    key = Identifier(identifier=True)


class CalledCommand:
    key = Identifier(identifier=True)


domain.command(CalledCommand)


class Registered(Aggregate):
    key = Identifier(identifier=True)


domain.register(Registered)


class Unread(VendorBase):
    key = Auto(identifier=True)
    ref = Auto()
    seen_at = DateTime(auto_now_add=True)
    code = String(identifier=True)
    sku = String(identifier=True, max_length=20)


class UnreadAttribute(vendor.Base):
    key = Auto(identifier=True)


class UnreadExpression(vendor.make_base()):
    key = Auto(identifier=True)
