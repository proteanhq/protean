"""Shipping messages whose class names repeat in ``billing``."""

from protean import Aggregate, Command, Event, ProcessManager
from protean.utils.mixins import handle
from tests.domain.duplicate_names.aggregates import Account, Shipment


class Created(Event, part_of=Shipment):
    shipment_id: str


class Archived(Command, part_of=Shipment):
    shipment_id: str


class Close(Command, part_of=Shipment):
    shipment_id: str


class Placed(Event, part_of=Account):
    __version__ = 2
    shipment_id: str


class Renamed(Event, part_of=Shipment):
    __version__ = 3
    shipment_id: str


class Shipped(Event, part_of=Shipment):
    __version__ = 2
    shipment_id: str


class Dispatched(Event, part_of=Shipment):
    shipment_id: str


class Ledger(Aggregate, fact_events=True):
    name: str | None = None


class Flow(ProcessManager):
    shipment_id: str | None = None

    @handle(Dispatched, start=True, correlate="shipment_id")
    def on_dispatched(self, event: Dispatched) -> None:
        self.shipment_id = event.shipment_id
