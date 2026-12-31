import pytest

from protean import Aggregate, Entity, Event
from protean.fields import field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import declared_fields


class Department(Aggregate, fact_events=True):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.init(traverse=False)


@pytest.fixture
def event_cls():
    return Department._fact_event_cls


def test_fact_event_class_generation(event_cls):
    assert event_cls.__name__ == "DepartmentFactEvent"
    assert issubclass(event_cls, Event)
    assert len(declared_fields(event_cls)) == 3

    assert all(
        field_name in declared_fields(event_cls)
        for field_name in ["name", "dean", "id"]
    )


def test_entity_is_a_value_object(event_cls):
    dean_field = declared_fields(event_cls)["dean"]

    assert embedded_value_object_cls(dean_field).__name__ == "DeanValueObject"


def test_dean_value_object_fields(event_cls):
    dean_field = declared_fields(event_cls)["dean"]
    dean_vo_cls = embedded_value_object_cls(dean_field)

    assert len(declared_fields(dean_vo_cls)) == 3
    assert all(
        field_name in declared_fields(dean_vo_cls)
        for field_name in ["name", "age", "id"]
    )
