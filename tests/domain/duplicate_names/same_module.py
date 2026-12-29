"""A command and an event that share one module and one class name."""

from protean import Command, Event
from tests.domain.duplicate_names.aggregates import Account


class Archived(Command, part_of=Account):
    account_id: str


ArchiveCommand = Archived


class Archived(Event, part_of=Account):
    account_id: str


ArchivedEvent = Archived
