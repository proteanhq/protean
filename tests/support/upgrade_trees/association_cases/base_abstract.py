from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate(abstract=True)
class Base:
    code = String(identifier=True, max_length=5)
    notes = HasMany("Note")


@d.aggregate
class Book(Base):
    title = String(max_length=5)


@d.entity(part_of=Book)
class Note:
    text = String(max_length=5)
