import pytest

from protean import Aggregate, Event, ValueObject
from protean.core.aggregate import element_to_fact_event
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import declared_fields


class File(ValueObject):
    url: String(max_length=1024)
    type: String(max_length=15)


class Resource(Aggregate, fact_events=True):
    title: String(required=True, max_length=50)
    associated_file = ValueObjectField(File)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(File)
    test_domain.register(Resource)
    test_domain.init(traverse=False)


def test_fact_event_includes_value_object_field():
    event_cls = element_to_fact_event(Resource)

    assert event_cls.__name__ == "ResourceFactEvent"
    assert issubclass(event_cls, Event)
    assert "associated_file" in declared_fields(event_cls)
    assert "title" in declared_fields(event_cls)
    assert "id" in declared_fields(event_cls)
