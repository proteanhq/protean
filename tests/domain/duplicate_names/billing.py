"""Billing messages whose class names repeat in ``shipping``."""

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class Created(BaseEvent):
    account_id = Identifier(required=True)


class Archived(BaseEvent):
    account_id = Identifier(required=True)


class Close(BaseCommand):
    account_id = Identifier(required=True)


class Placed(BaseEvent):
    account_id = Identifier(required=True)


class Renamed(BaseEvent):
    __version__ = 2
    account_id = Identifier(required=True)


class Shipped(BaseEvent):
    __version__ = 2
    account_id = Identifier(required=True)


class Invoiced(BaseEvent):
    account_id = Identifier(required=True)


class Ledger(BaseAggregate):
    name = String()


class Flow(BaseProcessManager):
    account_id = Identifier()

    @handle(Invoiced, start=True, correlate="account_id")
    def on_invoiced(self, event: Invoiced) -> None:
        self.account_id = event.account_id
