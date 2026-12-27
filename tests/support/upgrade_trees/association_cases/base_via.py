from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate
class Base:
    notes = HasMany("Note", via="base_id")


@d.aggregate
class Book(Base):
    title = String(max_length=5)


@d.entity(part_of=Book)
class Note:
    text = String(max_length=5)
