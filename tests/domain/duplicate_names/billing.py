"""Billing messages whose class names repeat in ``shipping``."""

from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.fields import Identifier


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
