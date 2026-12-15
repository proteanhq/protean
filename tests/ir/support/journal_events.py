"""Events that ``unraised_event_domain.Journal`` imports inside its methods.

With the events in this module, ``unraised_event_domain`` binds none of their
names at module level.
"""

from protean import Event
from protean.fields import Identifier


class Voided(Event, part_of="Journal"):
    journal_id = Identifier()


class Reversed(Event, part_of="Journal"):
    journal_id = Identifier()


class Archived(Event, part_of="Journal"):
    journal_id = Identifier()


class Flagged(Event, part_of="Journal"):
    journal_id = Identifier()


class Tallied(Event, part_of="Journal"):
    journal_id = Identifier()
