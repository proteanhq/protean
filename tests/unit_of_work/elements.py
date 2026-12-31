from protean import Aggregate, Event, Repository
from protean.fields import field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class PersonRepository(Repository, part_of=Person):
    pass


class PersonRegistered(Event, part_of="Person"):
    person_id: str
