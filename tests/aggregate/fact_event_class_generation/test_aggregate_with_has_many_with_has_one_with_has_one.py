import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import element_to_fact_event
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.fields.basic import ValueObjectList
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


@pytest.fixture
def event_cls():
    return element_to_fact_event(University)


def test_fact_event_class_generation(event_cls):
    assert event_cls.__name__ == "UniversityFactEvent"
    assert issubclass(event_cls, Event)
    assert len(declared_fields(event_cls)) == 3

    assert all(
        field_name in declared_fields(event_cls)
        for field_name in ["name", "departments", "id"]
    )


def test_departments_is_a_list_of_value_objects(event_cls):
    departments_field = declared_fields(event_cls)["departments"]

    assert isinstance(departments_field, ValueObjectList)
    assert isinstance(departments_field.content_type, ValueObjectField)
    assert (
        departments_field.content_type._value_object_cls.__name__
        == "DepartmentValueObject"
    )


def test_dean_is_a_value_object(event_cls):
    departments_field = declared_fields(event_cls)["departments"]
    dean_field = declared_fields(departments_field.content_type._value_object_cls)[
        "dean"
    ]
    dean_vo_cls = dean_field._value_object_cls

    assert issubclass(dean_vo_cls, ValueObject)
    assert dean_vo_cls.__name__ == "DeanValueObject"


def test_office_is_a_value_object(event_cls):
    departments_field = declared_fields(event_cls)["departments"]
    dean_field = declared_fields(departments_field.content_type._value_object_cls)[
        "dean"
    ]
    dean_vo_cls = dean_field._value_object_cls
    office_field = declared_fields(dean_vo_cls)["office"]
    office_vo_cls = office_field._value_object_cls

    assert issubclass(office_vo_cls, ValueObject)
    assert office_vo_cls.__name__ == "OfficeValueObject"


def test_department_value_object_fields(event_cls):
    departments_field = declared_fields(event_cls)["departments"]
    department_vo_cls = departments_field.content_type._value_object_cls

    assert len(declared_fields(department_vo_cls)) == 3
    assert all(
        field_name in declared_fields(department_vo_cls)
        for field_name in ["name", "dean", "id"]
    )


def test_dean_value_object_fields(event_cls):
    departments_field = declared_fields(event_cls)["departments"]
    dean_field = declared_fields(departments_field.content_type._value_object_cls)[
        "dean"
    ]
    dean_vo_cls = dean_field._value_object_cls

    assert len(declared_fields(dean_vo_cls)) == 4
    assert all(
        field_name in declared_fields(dean_vo_cls)
        for field_name in ["name", "age", "office", "id"]
    )


def test_office_value_object_fields(event_cls):
    departments_field = declared_fields(event_cls)["departments"]
    dean_field = declared_fields(departments_field.content_type._value_object_cls)[
        "dean"
    ]
    dean_vo_cls = dean_field._value_object_cls
    office_field = declared_fields(dean_vo_cls)["office"]
    office_vo_cls = office_field._value_object_cls

    assert len(declared_fields(office_vo_cls)) == 3
    assert all(
        field_name in declared_fields(office_vo_cls)
        for field_name in ["building", "room", "id"]
    )
