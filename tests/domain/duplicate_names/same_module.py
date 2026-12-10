"""A command and an event that share one module and one class name."""

from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.fields import Identifier


class Archived(BaseCommand):
    account_id = Identifier(required=True)


ArchiveCommand = Archived


class Archived(BaseEvent):
    account_id = Identifier(required=True)


ArchivedEvent = Archived
