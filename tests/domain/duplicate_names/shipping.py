"""Shipping messages whose class names repeat in ``billing``."""

from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.fields import Identifier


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
