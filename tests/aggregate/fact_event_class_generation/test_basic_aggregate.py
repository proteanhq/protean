import pytest

from protean import Aggregate, Event
from protean.core.aggregate import element_to_fact_event
from protean.fields import field
from protean.utils.reflection import declared_fields


class University(Aggregate, fact_events=True):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.init(traverse=False)


def test_fact_event_class_generation():
    event_cls = element_to_fact_event(University)

    assert event_cls.__name__ == "UniversityFactEvent"
    assert issubclass(event_cls, Event)
    assert len(declared_fields(event_cls)) == 2

    assert all(
        field_name in declared_fields(event_cls) for field_name in ["name", "id"]
    )
