import pytest

from protean import Aggregate, Event, EventHandler
from protean.utils import _fully_qualified_name


class User(Aggregate):
    email: str | None = None
    name: str | None = None


class Registered(Event):
    user_id: str | None = None
    email: str | None = None


class UserEventHandlers(EventHandler, part_of=User):
    pass


def test_registering_an_event_handler_manually(test_domain):
    try:
        test_domain.register(UserEventHandlers)
    except Exception:
        pytest.fail("Failed to register an Event Handler manually")

    assert (
        _fully_qualified_name(UserEventHandlers) in test_domain.registry.event_handlers
    )


def test_registering_an_event_handler_via_annotation(test_domain):
    try:
        test_domain.register(UserEventHandlers)

    except Exception:
        pytest.fail("Failed to register an Event Handler via annotation")

    assert (
        _fully_qualified_name(UserEventHandlers) in test_domain.registry.event_handlers
    )
