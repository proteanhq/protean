"""Billing messages whose class names repeat in ``shipping``."""

from protean import Aggregate, Command, Event, ProcessManager
from protean.fields import Identifier, String
from protean.utils.mixins import handle
from tests.domain.duplicate_names.aggregates import Account


class Created(Event, part_of=Account):
    account_id = Identifier(required=True)


class Archived(Event, part_of=Account):
    account_id = Identifier(required=True)


class Close(Command, part_of=Account):
    account_id = Identifier(required=True)


class Placed(Event, part_of=Account):
    account_id = Identifier(required=True)


class Renamed(Event, part_of=Account):
    __version__ = 2
    account_id = Identifier(required=True)


class Shipped(Event, part_of=Account):
    __version__ = 2
    account_id = Identifier(required=True)


class Invoiced(Event, part_of=Account):
    account_id = Identifier(required=True)


class Ledger(Aggregate, fact_events=True):
    name = String()


class Flow(ProcessManager):
    account_id = Identifier()

    @handle(Invoiced, start=True, correlate="account_id")
    def on_invoiced(self, event: Invoiced) -> None:
        self.account_id = event.account_id
