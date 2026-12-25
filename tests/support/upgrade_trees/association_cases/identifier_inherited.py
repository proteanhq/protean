from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate(abstract=True)
class Coded:
    code = String(identifier=True, max_length=5)


@d.aggregate
class Book(Coded):
    notes = HasMany("Note")


@d.entity(part_of=Book)
class Note:
    text = String(max_length=5)
