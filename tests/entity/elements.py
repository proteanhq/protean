from enum import Enum

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import Auto, HasMany, HasOne, Integer, String


class Account(Aggregate):
    account_number: String(max_length=50, required=True)


class AbstractPerson(Aggregate, abstract=True):
    age: Integer(default=5)


class ConcretePerson(Entity, part_of=Account):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)


class Person(Entity, part_of=Account):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


class PersonAutoSSN(Entity, part_of=Account):
    ssn: Auto(identifier=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


class PersonExplicitID(Entity, part_of=Account):
    ssn: String(max_length=36, identifier=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


class Relative(Entity, part_of=Account):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)
    relative_of = HasOne(Person)


class Adult(Person, part_of=Account):
    pass


class NotAPerson(Entity, part_of=Account):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


class DbPerson(Entity, part_of=Account):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


class SqlPerson(Person, part_of=Account):
    pass


class OrderedPerson(Entity):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    age: Integer(default=21)


class OrderedPersonSubclass(Person):
    pass


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Area(Aggregate):
    name: String(max_length=50)
    buildings = HasMany("Building")


class Building(Entity, part_of=Area):
    name: String(max_length=50)
    floors: Integer()
    status: String(choices=BuildingStatus)

    @classmethod
    def build(cls, name: str, floors: int, status: str | None = None) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE.value
            else:
                status = BuildingStatus.WIP.value
        return cls(name=name, floors=floors, status=status)

    @invariant.post
    def test_building_status_to_be_done_if_floors_above_4(self):
        if self.floors >= 4 and self.status != BuildingStatus.DONE.value:
            raise ValidationError(
                {"_entity": ["Building status should be DONE if floors are above 4"]}
            )
