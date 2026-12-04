import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Integer, String


class University(BaseAggregate):
    name: String(max_length=50)
    departments = HasMany("Department")


class Department(BaseEntity):
    name: String(max_length=50)
    dean = HasOne("Dean")


class Dean(BaseEntity):
    name: String(max_length=50)
    age: Integer(min_value=21)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(Department, part_of=University)
    test_domain.register(Dean, part_of=Department)
    test_domain.init(traverse=False)


def test_assignment_of_wrong_association_type_to_has_many():
    with pytest.raises(ValidationError):
        University(name="MIT", departments=Dean(name="John Doe", age=45))

    with pytest.raises(ValidationError):
        university = University(name="MIT")
        university.add_departments(Dean(name="John Doe", age=45))

    with pytest.raises(ValidationError):
        university = University(name="MIT")
        university.departments = Dean(name="John Doe", age=45)

    with pytest.raises(ValidationError):
        university = University(name="MIT")
        university.departments = [Dean(name="John Doe", age=45)]

    with pytest.raises(ValidationError):
        university = University(name="MIT")
        university.departments = [
            Department(name="Computer Science"),
            Dean(name="John Doe", age=45),
        ]


def test_assignment_of_wrong_association_type_to_has_one():
    with pytest.raises(ValidationError):
        Department(name="Computer Science", dean=University(name="MIT"))

    with pytest.raises(ValidationError):
        department = Department(name="Computer Science")
        department.dean = University(name="MIT")


DEAN_TYPE_ERROR = {"_entity": ["Value assigned to 'dean' is not of type 'Dean'"]}
DEPARTMENTS_TYPE_ERROR = {
    "_entity": ["Value assigned to 'departments' is not of type 'Department'"]
}


class TestPlainValueAssignedToHasOne:
    def test_plain_value_in_constructor_raises_validation_error(self):
        with pytest.raises(ValidationError) as exc:
            Department(name="Computer Science", dean="x")

        assert exc.value.messages == DEAN_TYPE_ERROR

    def test_plain_value_in_assignment_raises_validation_error(self):
        department = Department(name="Computer Science")

        with pytest.raises(ValidationError) as exc:
            department.dean = 5

        assert exc.value.messages == DEAN_TYPE_ERROR

    def test_failed_assignment_keeps_the_current_dean(self):
        dean = Dean(name="John Doe", age=45)
        department = Department(name="Computer Science", dean=dean)

        with pytest.raises(ValidationError):
            department.dean = 5

        assert department.dean is dean

    def test_dict_with_valid_fields_is_accepted(self):
        department = Department(
            name="Computer Science", dean={"name": "John", "age": 45}
        )

        assert isinstance(department.dean, Dean)
        assert department.dean.name == "John"


class TestPlainValueAssignedToHasMany:
    def test_list_of_plain_values_in_constructor_raises_validation_error(self):
        with pytest.raises(ValidationError) as exc:
            University(name="MIT", departments=["x"])

        assert exc.value.messages == DEPARTMENTS_TYPE_ERROR

    def test_plain_value_in_constructor_raises_validation_error(self):
        with pytest.raises(ValidationError) as exc:
            University(name="MIT", departments="x")

        assert exc.value.messages == DEPARTMENTS_TYPE_ERROR

    def test_list_of_plain_values_in_assignment_raises_validation_error(self):
        university = University(name="MIT")

        with pytest.raises(ValidationError) as exc:
            university.departments = [1]

        assert exc.value.messages == DEPARTMENTS_TYPE_ERROR

    def test_plain_value_passed_to_add_raises_validation_error(self):
        university = University(name="MIT")

        with pytest.raises(ValidationError) as exc:
            university.add_departments("x")

        assert exc.value.messages == DEPARTMENTS_TYPE_ERROR

    def test_failed_add_leaves_departments_unchanged(self):
        department = Department(name="Computer Science")
        university = University(name="MIT", departments=[department])
        university._temp_cache["departments"].added.clear()

        with pytest.raises(ValidationError):
            university.add_departments("x")

        assert university.departments == [department]
        assert university._temp_cache["departments"].added == {}

    def test_list_of_dicts_is_accepted(self):
        university = University(name="MIT", departments=[{"name": "CS"}])

        assert len(university.departments) == 1
        assert isinstance(university.departments[0], Department)
        assert university.departments[0].name == "CS"
