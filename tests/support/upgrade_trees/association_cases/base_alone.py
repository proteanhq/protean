from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate(abstract=True)
class Base:
    code = String(identifier=True, max_length=5)
    notes = HasMany("Note")


@d.entity(part_of=Base)
class Note:
    text = String(max_length=5)
