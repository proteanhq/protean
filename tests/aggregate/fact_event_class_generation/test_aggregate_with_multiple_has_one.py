import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import element_to_fact_event
from protean.fields import field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import declared_fields


class Department(Aggregate, fact_events=True):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None
    location: "Location | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)


class Location(Entity, part_of=Department):
    building: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.register(Location)
    test_domain.init(traverse=False)


@pytest.fixture
def event_cls():
    return element_to_fact_event(Department)


def test_fact_event_class_generation(event_cls):
    assert event_cls.__name__ == "DepartmentFactEvent"
    assert issubclass(event_cls, Event)
    assert len(declared_fields(event_cls)) == 4

    assert all(
        field_name in declared_fields(event_cls)
        for field_name in ["name", "dean", "location", "id"]
    )


def test_dean_entity_is_a_value_object(event_cls):
    dean_field = declared_fields(event_cls)["dean"]

    assert embedded_value_object_cls(dean_field).__name__ == "DeanValueObject"


def test_location_entity_is_a_value_object(event_cls):
    location_field = declared_fields(event_cls)["location"]

    assert embedded_value_object_cls(location_field).__name__ == "LocationValueObject"


def test_dean_value_object_fields(event_cls):
    dean_field = declared_fields(event_cls)["dean"]
    dean_vo_cls = embedded_value_object_cls(dean_field)

    assert len(declared_fields(dean_vo_cls)) == 3
    assert all(
        field_name in declared_fields(dean_vo_cls)
        for field_name in ["name", "age", "id"]
    )


def test_location_value_object_fields(event_cls):
    location_field = declared_fields(event_cls)["location"]
    location_vo_cls = embedded_value_object_cls(location_field)

    assert len(declared_fields(location_vo_cls)) == 2
    assert all(
        field_name in declared_fields(location_vo_cls)
        for field_name in ["building", "id"]
    )
