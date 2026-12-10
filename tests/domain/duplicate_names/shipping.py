"""Shipping messages whose class names repeat in ``billing``."""

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class Created(BaseEvent):
    shipment_id = Identifier(required=True)


class Archived(BaseCommand):
    shipment_id = Identifier(required=True)


class Close(BaseCommand):
    shipment_id = Identifier(required=True)


class Placed(BaseEvent):
    __version__ = 2
    shipment_id = Identifier(required=True)


class Renamed(BaseEvent):
    __version__ = 3
    shipment_id = Identifier(required=True)


class Shipped(BaseEvent):
    __version__ = 2
    shipment_id = Identifier(required=True)


class Dispatched(BaseEvent):
    shipment_id = Identifier(required=True)


class Ledger(BaseAggregate):
    name = String()


class Flow(BaseProcessManager):
    shipment_id = Identifier()

    @handle(Dispatched, start=True, correlate="shipment_id")
    def on_dispatched(self, event: Dispatched) -> None:
        self.shipment_id = event.shipment_id
