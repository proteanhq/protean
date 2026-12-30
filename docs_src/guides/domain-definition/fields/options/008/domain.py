# --8<-- [start:full]
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    email: str | None = field(max_length=255, unique=True, default=None)
    name: str


class PersonMemoryModel(DatabaseModel, part_of=Person, database_type="memory"):
    name = "fullname"


# --8<-- [end:full]

domain.init()
