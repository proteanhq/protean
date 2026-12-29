import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import apply
from protean.fields import field


class Department(Entity, part_of="University"):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)
    office: "Office | None" = None


class Office(Entity, part_of=Dean):
    building: str | None = field(max_length=25, default=None)
    room: int | None = field(min_value=1, default=None)


class OfficeVO(ValueObject):
    id: str | None = None
    building: str | None = field(max_length=25, default=None)
    room: int | None = field(min_value=1, default=None)


class DeanVO(ValueObject):
    id: str | None = None
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)
    office: OfficeVO | None = None


class DepartmentVO(ValueObject):
    id: str | None = None
    name: str | None = field(max_length=50, default=None)
    dean: DeanVO | None = None


class UniversityCreated(Event, part_of="University"):
    id: str = field(identifier=True)
    name: str | None = field(max_length=50, default=None)
    departments: list[DepartmentVO] = field(default_factory=list)


class NameChanged(Event, part_of="University"):
    id: str = field(identifier=True)
    name: str | None = field(max_length=50, default=None)


class University(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)
    departments: list[Department] = field(default_factory=list)

    def raise_event(self):
        payload = self.to_dict()
        del payload["_version"]
        self.raise_(UniversityCreated.from_dict(payload))

    def change_name(self, name):
        self.raise_(NameChanged(id=self.id, name=name))

    @apply
    def on_university_created(self, event: UniversityCreated):
        self.id = event.id
        self.name = event.name
        departments = []
        for dept_vo in event.departments or []:
            dean_vo = dept_vo.dean
            office = None
            dean = None
            if dean_vo:
                if dean_vo.office:
                    office = Office(
                        building=dean_vo.office.building,
                        room=dean_vo.office.room,
                    )
                dean = Dean(
                    name=dean_vo.name,
                    age=dean_vo.age,
                    office=office,
                )
            departments.append(Department(name=dept_vo.name, dean=dean))
        self.departments = departments

    @apply
    def on_name_changed(self, event: NameChanged):
        self.name = event.name


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.register(Office)
    test_domain.register(UniversityCreated)
    test_domain.register(NameChanged)
    test_domain.init(traverse=False)


@pytest.fixture
def university(test_domain):
    university = University(
        name="MIT",
        departments=[
            Department(
                name="Computer Science",
                dean=Dean(
                    name="John Doe", age=45, office=Office(building="NE43", room=123)
                ),
            ),
            Department(
                name="Electrical Engineering",
                dean=Dean(
                    name="Jane Smith", age=50, office=Office(building="NE43", room=124)
                ),
            ),
        ],
    )
    university.raise_event()
    test_domain.repository_for(University).add(university)

    return university


def test_aggregate_persistence(test_domain, university):
    refreshed_university = test_domain.repository_for(University).get(university.id)

    assert refreshed_university.id == university.id
    assert refreshed_university.name == university.name
    assert len(refreshed_university.departments) == 2
    assert refreshed_university.departments[0].name == university.departments[0].name
    assert refreshed_university.departments[1].name == university.departments[1].name
    assert (
        refreshed_university.departments[0].dean.name
        == university.departments[0].dean.name
    )
    assert (
        refreshed_university.departments[1].dean.name
        == university.departments[1].dean.name
    )
    assert (
        refreshed_university.departments[0].dean.office.building
        == university.departments[0].dean.office.building
    )
    assert (
        refreshed_university.departments[1].dean.office.building
        == university.departments[1].dean.office.building
    )
    assert (
        refreshed_university.departments[0].dean.office.room
        == university.departments[0].dean.office.room
    )
    assert (
        refreshed_university.departments[1].dean.office.room
        == university.departments[1].dean.office.room
    )


def test_aggregate_persistence_after_update(test_domain, university):
    refreshed_university = test_domain.repository_for(University).get(university.id)

    refreshed_university.change_name("Harvard")
    test_domain.repository_for(University).add(refreshed_university)

    refreshed_university = test_domain.repository_for(University).get(
        refreshed_university.id
    )

    assert refreshed_university.name == "Harvard"
