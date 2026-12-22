from protean import Aggregate, Event, Repository
from protean.fields import Identifier, Integer, String


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)


class PersonRepository(Repository, part_of=Person):
    pass


class PersonRegistered(Event):
    person_id: Identifier(required=True)
