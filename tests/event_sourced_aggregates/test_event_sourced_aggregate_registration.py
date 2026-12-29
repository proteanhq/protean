import pytest

from protean import Aggregate
from protean.utils import _fully_qualified_name


class User(Aggregate, event_sourced=True):
    name: str | None = None
    age: int | None = None


class Person(Aggregate, event_sourced=True):
    name: str | None = None
    age: int | None = None


def test_registering_an_event_sourced_aggregate_manually(test_domain):
    try:
        test_domain.register(User)
    except Exception:
        pytest.fail("Failed to register an Event Sourced Aggregate")

    assert _fully_qualified_name(User) in test_domain.registry.aggregates


def test_registering_an_event_sourced_aggregate_via_annotation(test_domain):
    try:
        test_domain.register(Person)

    except Exception:
        pytest.fail("Failed to register an Event Sourced Aggregate via annotation")

    assert _fully_qualified_name(Person) in test_domain.registry.aggregates
