from enum import Enum

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field


class Account(Aggregate):
    account_number: str = field(max_length=50)


class AbstractPerson(Aggregate, abstract=True):
    age: int = 5


class ConcretePerson(Entity, part_of=Account):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)


class Person(Entity, part_of=Account):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonAutoSSN(Entity, part_of=Account):
    ssn: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonExplicitID(Entity, part_of=Account):
    ssn: str = field(identifier=True, max_length=36)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class Relative(Entity, part_of=Account):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21
    relative_of: Person | None = None


class Adult(Person, part_of=Account):
    pass


class NotAPerson(Entity, part_of=Account):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class DbPerson(Entity, part_of=Account):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class SqlPerson(Person, part_of=Account):
    pass


class OrderedPerson(Entity):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class OrderedPersonSubclass(Person):
    pass


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Area(Aggregate):
    name: str | None = field(max_length=50, default=None)
    buildings: list["Building"] = field(default_factory=list)


class Building(Entity, part_of=Area):
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None

    @classmethod
    def build(cls, name: str, floors: int, status: str | None = None) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE
            else:
                status = BuildingStatus.WIP
        return cls(name=name, floors=floors, status=status)

    @invariant.post
    def test_building_status_to_be_done_if_floors_above_4(self):
        if self.floors >= 4 and self.status != BuildingStatus.DONE:
            raise ValidationError(
                {"_entity": ["Building status should be DONE if floors are above 4"]}
            )
