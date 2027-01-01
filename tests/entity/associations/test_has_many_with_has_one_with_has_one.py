import pytest

from protean import Aggregate, Entity
from protean.fields import field
from protean.utils.reflection import declared_fields


class University(Aggregate):
    name: str | None = field(max_length=50, default=None)
    departments: list["Department"] = field(default_factory=list)


class Department(Entity, part_of=University):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)
    office: "Office | None" = None


class Office(Entity, part_of=Dean):
    building: str | None = field(max_length=25, default=None)
    room: int | None = field(min_value=1, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.register(Office)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyWithHasOneWithHasOne:
    @pytest.fixture
    def university(self, test_domain):
        office = Office(id="1", building="Building 1", room=101)
        dean = Dean(id="2", name="John Doe", age=45, office=office)
        department1 = Department(id="31", name="Computer Science", dean=dean)
        department2 = Department(id="32", name="Electrical Engineering")
        university = University(
            id="4", name="MIT", departments=[department1, department2]
        )

        test_domain.repository_for(University).add(university)

        return test_domain.repository_for(University).get(university.id)

    def test_1st_level_associations(self):
        assert (
            declared_fields(University)["departments"].__class__.__name__ == "_HasMany"
        )
        assert declared_fields(University)["departments"].field_name == "departments"
        assert declared_fields(University)["departments"].to_cls == Department

        assert declared_fields(Department)["dean"].__class__.__name__ == "_HasOne"
        assert declared_fields(Department)["dean"].field_name == "dean"
        assert declared_fields(Department)["dean"].to_cls == Dean

        assert declared_fields(Dean)["office"].__class__.__name__ == "_HasOne"
        assert declared_fields(Dean)["office"].field_name == "office"
        assert declared_fields(Dean)["office"].to_cls == Office

    def test_university_basic_structure(self):
        office = Office(building="Building 1", room=101)
        dean = Dean(name="John Doe", age=45, office=office)
        department = Department(name="Computer Science", dean=dean)
        university = University(name="MIT", departments=[department])

        assert university.departments[0] == department
        assert department.university_id == university.id
        assert university.departments[0].dean == dean
        assert university.departments[0].dean.department_id == department.id
        assert university.departments[0].dean.office == office
        assert university.departments[0].dean.office.dean_id == dean.id

    def test_switch_deans_office(self, test_domain, university):
        new_office = Office(building="Building 2", room=201)
        university.departments[0].dean.office = new_office

        test_domain.repository_for(University).add(university)

        university = test_domain.repository_for(University).get(university.id)
        assert university.departments[0].dean.office == new_office
        assert (
            university.departments[0].dean.office.dean_id
            == university.departments[0].dean.id
        )
