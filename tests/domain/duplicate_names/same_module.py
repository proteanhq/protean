"""A command and an event that share one module and one class name."""

from protean import Command, Event
from protean.fields import Identifier
from tests.domain.duplicate_names.aggregates import Account


class Archived(Command, part_of=Account):
    account_id = Identifier(required=True)


ArchiveCommand = Archived


class Archived(Event, part_of=Account):
    account_id = Identifier(required=True)


ArchivedEvent = Archived
