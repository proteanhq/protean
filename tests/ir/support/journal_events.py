"""Events that ``unraised_event_domain.Journal`` imports inside its methods.

With the events in this module, ``unraised_event_domain`` binds none of their
names at module level.
"""

from protean import Event


class Voided(Event, part_of="Journal"):
    journal_id: str | None = None


class Reversed(Event, part_of="Journal"):
    journal_id: str | None = None


class Archived(Event, part_of="Journal"):
    journal_id: str | None = None


class Flagged(Event, part_of="Journal"):
    journal_id: str | None = None


class Tallied(Event, part_of="Journal"):
    journal_id: str | None = None
