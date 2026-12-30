# --8<-- [start:aggregate]
import itertools

from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="Auditing")

_entry_numbers = itertools.count(1)


def next_entry_number() -> int:
    return next(_entry_numbers)


class AuditEntry(Aggregate):
    entry_id: str = auto(identifier=True)
    entry_number: int = field(default_factory=next_entry_number, unique=True)
    message: str = field(max_length=500)


# --8<-- [end:aggregate]

domain.init()
