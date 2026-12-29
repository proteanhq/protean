"""Billing messages whose class names repeat in ``shipping``."""

from protean import Aggregate, Command, Event, ProcessManager
from protean.utils.mixins import handle
from tests.domain.duplicate_names.aggregates import Account


class Created(Event, part_of=Account):
    account_id: str


class Archived(Event, part_of=Account):
    account_id: str


class Close(Command, part_of=Account):
    account_id: str


class Placed(Event, part_of=Account):
    account_id: str


class Renamed(Event, part_of=Account):
    __version__ = 2
    account_id: str


class Shipped(Event, part_of=Account):
    __version__ = 2
    account_id: str


class Invoiced(Event, part_of=Account):
    account_id: str


class Ledger(Aggregate, fact_events=True):
    name: str | None = None


class Flow(ProcessManager):
    account_id: str | None = None

    @handle(Invoiced, start=True, correlate="account_id")
    def on_invoiced(self, event: Invoiced) -> None:
        self.account_id = event.account_id
