from protean import Aggregate, ApplicationService, Command, Event
from protean.core.unit_of_work import UnitOfWork
from protean.fields import field
from protean.utils.globals import current_domain


class PersonCommand(Command):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21

    @classmethod
    def add_newcomer(cls, person_dict):
        newcomer = Person(
            first_name=person_dict["first_name"],
            last_name=person_dict["last_name"],
            age=person_dict["age"],
        )

        current_domain.publish(PersonAdded(**newcomer.to_dict()))

        return newcomer


class PersonAdded(Event, part_of=Person):
    id: str
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class PersonService(ApplicationService):
    @classmethod
    def add(cls, command: PersonCommand):
        with UnitOfWork():
            newcomer = Person.add_newcomer(command.to_dict())

            person_repo = current_domain.repository_for(Person)
            person_repo.add(newcomer)

        return newcomer
