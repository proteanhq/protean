# --8<-- [start:aggregate]
import itertools

from protean import Aggregate, Domain
from protean.fields import Auto, String, field

domain = Domain(name="Auditing")

_entry_numbers = itertools.count(1)


def next_entry_number() -> int:
    return next(_entry_numbers)


class AuditEntry(Aggregate):
    entry_id: Auto(identifier=True)
    entry_number: int = field(default_factory=next_entry_number, unique=True)
    message: String(max_length=500, required=True)


# --8<-- [end:aggregate]

domain.init()
