import pytest

from protean import Aggregate, Event, ValueObject
from protean.core.aggregate import element_to_fact_event
from protean.fields import field
from protean.utils.reflection import declared_fields


class File(ValueObject):
    url: str | None = field(max_length=1024, default=None)
    type: str | None = field(max_length=15, default=None)


class Resource(Aggregate, fact_events=True):
    title: str = field(max_length=50)
    associated_file: File | None = None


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
