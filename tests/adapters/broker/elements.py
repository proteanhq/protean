from protean import Aggregate, Event
from protean.fields import Auto, Integer, String


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)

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
    id: Auto(identifier=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
