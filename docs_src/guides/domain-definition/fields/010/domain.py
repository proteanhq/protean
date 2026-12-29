from protean import Aggregate, DatabaseModel, Domain

domain = Domain(name="People")


# --8<-- [start:aggregate]
class Person(Aggregate):
    name: str
    email: str | None = None


class PersonMemoryModel(DatabaseModel, part_of=Person, database_type="memory"):
    name = "full_name"


# --8<-- [end:aggregate]

domain.init()
