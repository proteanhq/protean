from protean import Aggregate, Event
from protean.fields import field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21

    @classmethod
    def add_newcomer(cls, person_dict):
        newcomer = Person(
            id=person_dict["id"],
            first_name=person_dict["first_name"],
            last_name=person_dict["last_name"],
            age=person_dict["age"],
        )

        newcomer.raise_(
            PersonAdded(
                id=newcomer.id,
                first_name=newcomer.first_name,
                last_name=newcomer.last_name,
                age=newcomer.age,
            )
        )
        return newcomer


class PersonAdded(Event, part_of=Person):
    id: str = field(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
