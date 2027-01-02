import pytest

from protean import Aggregate, Entity
from protean.exceptions import ValidationError
from protean.fields import field
from protean.fields.association import _Reference
from protean.utils.globals import current_domain
from protean.utils.reflection import fields


class University(Aggregate):
    name: str | None = field(max_length=50, default=None)
    departments: list["Department"] = field(default_factory=list)


class Department(Entity, part_of=University):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)


class Library(Aggregate):
    name: str | None = field(max_length=50, default=None)


def _reads_departments(value):
    # Only a ``University`` has ``departments``.
    value.departments


class Book(Entity, part_of=Library):
    title: str | None = field(max_length=50, default=None)
    university = _Reference("University", validators=[_reads_departments])


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.register(Library)
    test_domain.register(Book)
    test_domain.init(traverse=False)


def test_assignment_of_wrong_association_type_to_has_many():
    with pytest.raises(ValidationError):
        University(name="MIT", departments=Dean(name="John Doe", age=45))

    with pytest.raises(ValidationError):
        university = University(name="MIT")
        university.departments.append(Dean(name="John Doe", age=45))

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

    def test_from_dict_builds_the_child(self):
        department = Department.from_dict(
            {"name": "Computer Science", "dean": {"name": "John", "age": 45}}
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

    def test_plain_value_passed_to_append_raises_validation_error(self):
        university = University(name="MIT")

        with pytest.raises(ValidationError) as exc:
            university.departments.append("x")

        assert exc.value.messages == DEPARTMENTS_TYPE_ERROR

    def test_failed_append_leaves_departments_unchanged(self):
        department = Department(name="Computer Science")
        university = University(name="MIT", departments=[department])
        university._temp_cache["departments"].added.clear()

        with pytest.raises(ValidationError):
            university.departments.append("x")

        assert university.departments == [department]
        assert university._temp_cache["departments"].added == {}

    def test_from_dict_builds_each_child_in_a_list(self):
        university = University.from_dict(
            {"name": "MIT", "departments": [{"name": "CS"}]}
        )

        assert len(university.departments) == 1
        assert isinstance(university.departments[0], Department)
        assert university.departments[0].name == "CS"


UNIVERSITY_TYPE_ERROR = {
    "_entity": ["Value assigned to 'university' is not of type 'University'"]
}


class TestWrongClassAssignedToReference:
    def test_object_of_another_aggregate_in_constructor_raises_validation_error(self):
        with pytest.raises(ValidationError) as exc:
            Department(name="Computer Science", university=Library(name="Central"))

        assert exc.value.messages == UNIVERSITY_TYPE_ERROR

    def test_object_of_another_aggregate_in_assignment_raises_validation_error(self):
        department = Department(name="Computer Science")

        with pytest.raises(ValidationError) as exc:
            department.university = Library(name="Central")

        assert exc.value.messages == UNIVERSITY_TYPE_ERROR

    def test_failed_assignment_keeps_the_current_university(self):
        department = Department(name="Computer Science")
        university = University(name="MIT", departments=[department])
        current_domain.repository_for(University).add(university)

        with pytest.raises(ValidationError):
            department.university = Library(name="Central")

        assert department.university is university
        assert department.university_id == university.id
        assert not department.state_.is_changed

    def test_object_of_the_target_class_is_accepted(self):
        first = University(name="MIT")
        second = University(name="Stanford")
        department = Department(name="Computer Science", university=first)

        department.university = second

        assert department.university is second
        assert department.university_id == second.id

    def test_none_resets_the_link(self):
        university = University(name="MIT")
        department = Department(name="Computer Science", university=university)

        department.university = None

        assert department.university is None
        assert getattr(department, "university_id", None) is None

    def test_failed_set_writes_nothing(self):
        department = Department(name="Computer Science")
        university = University(name="MIT", departments=[department])
        current_domain.repository_for(University).add(university)

        # The descriptor call skips the entity's undo-on-failure wrapper.
        with pytest.raises(ValidationError):
            fields(Department)["university"].__set__(
                department, Library(name="Central")
            )

        assert department.university is university
        assert department.university_id == university.id
        assert not department.state_.is_changed


class TestWrongClassAssignedToDeclaredReference:
    # ``Book.university`` is declared with a name and a validator, and its target
    # is neither the root nor the owner of ``Book``.

    def test_object_of_another_aggregate_in_constructor_raises_validation_error(self):
        with pytest.raises(ValidationError) as exc:
            Book(title="SICP", university=Library(name="Central"))

        assert exc.value.messages == UNIVERSITY_TYPE_ERROR

    def test_object_of_another_aggregate_in_assignment_raises_validation_error(self):
        book = Book(title="SICP")

        with pytest.raises(ValidationError) as exc:
            book.university = Library(name="Central")

        assert exc.value.messages == UNIVERSITY_TYPE_ERROR

    def test_wrong_class_is_reported_with_another_fields_error(self):
        with pytest.raises(ValidationError) as exc:
            Book(title="x" * 60, university=Library(name="Central"))

        assert exc.value.messages == {
            "title": ["String should have at most 50 characters"],
            **UNIVERSITY_TYPE_ERROR,
        }

    def test_falsy_value_raises_validation_error(self):
        university = University(name="MIT")
        book = Book(title="SICP", university=university)

        with pytest.raises(ValidationError) as exc:
            book.university = 0

        assert exc.value.messages == UNIVERSITY_TYPE_ERROR
        assert book.university is university

    def test_empty_string_resets_the_link(self):
        book = Book(title="SICP", university=University(name="MIT"))

        book.university = ""

        assert book.university is None

    def test_object_of_the_target_class_is_accepted(self):
        university = University(name="MIT")
        book = Book(title="SICP")

        book.university = university

        assert book.university is university
        assert book.university_id == university.id
