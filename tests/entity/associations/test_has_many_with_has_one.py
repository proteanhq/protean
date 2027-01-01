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


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyWithHasOne:
    @pytest.fixture
    def university(self, test_domain):
        dean = Dean(id="dean-1", name="John Doe", age=45)
        department1 = Department(id="dept-1", name="Computer Science", dean=dean)
        department2 = Department(id="dept-2", name="Electrical Engineering")
        university = University(
            id="uni-1", name="MIT", departments=[department1, department2]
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

    def test_university_basic_structure(self):
        dean = Dean(id="dean-1", name="John Doe", age=45)
        department = Department(id="dept-1", name="Computer Science", dean=dean)
        university = University(id="uni-1", name="MIT", departments=[department])

        assert university.departments[0] == department
        assert department.university_id == university.id
        assert university.departments[0].dean == dean
        assert university.departments[0].dean.department_id == department.id

    def test_add_department_to_university(self, test_domain, university):
        department = Department(id="dept-3", name="Mechanical Engineering")
        university.departments.append(department)

        test_domain.repository_for(University).add(university)

        refreshed_university = test_domain.repository_for(University).get(university.id)

        assert len(refreshed_university.departments) == 3
        new_department = next(
            dept for dept in refreshed_university.departments if dept.id == "dept-3"
        )
        assert new_department == department
        assert new_department.university_id == university.id
        assert new_department.dean is None
