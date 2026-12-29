# --8<-- [start:full]
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    email: String(unique=True)
    name: str


class PersonMemoryModel(DatabaseModel, part_of=Person, database_type="memory"):
    name = "fullname"


# --8<-- [end:full]

domain.init()
