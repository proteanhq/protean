"""Shipping messages whose class names repeat in ``billing``."""

from protean import Aggregate, Command, Event, ProcessManager
from protean.fields import Identifier, String
from protean.utils.mixins import handle
from tests.domain.duplicate_names.aggregates import Account, Shipment


class Created(Event, part_of=Shipment):
    shipment_id = Identifier(required=True)


class Archived(Command, part_of=Shipment):
    shipment_id = Identifier(required=True)


class Close(Command, part_of=Shipment):
    shipment_id = Identifier(required=True)


class Placed(Event, part_of=Account):
    __version__ = 2
    shipment_id = Identifier(required=True)


class Renamed(Event, part_of=Shipment):
    __version__ = 3
    shipment_id = Identifier(required=True)


class Shipped(Event, part_of=Shipment):
    __version__ = 2
    shipment_id = Identifier(required=True)


class Dispatched(Event, part_of=Shipment):
    shipment_id = Identifier(required=True)


class Ledger(Aggregate, fact_events=True):
    name = String()


class Flow(ProcessManager):
    shipment_id = Identifier()

    @handle(Dispatched, start=True, correlate="shipment_id")
    def on_dispatched(self, event: Dispatched) -> None:
        self.shipment_id = event.shipment_id
