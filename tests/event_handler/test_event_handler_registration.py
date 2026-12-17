import pytest

from protean import Aggregate, Event, EventHandler
from protean.fields import Identifier, String
from protean.utils import _fully_qualified_name


class User(Aggregate):
    email: String()
    name: String()


class Registered(Event):
    user_id: Identifier()
    email: String()


def test_registering_an_event_handler_manually(test_domain):
    class UserEventHandlers(EventHandler, part_of=User):
        pass

    try:
        test_domain.register(UserEventHandlers)
    except Exception:
        pytest.fail("Failed to register an Event Handler manually")

    assert (
        _fully_qualified_name(UserEventHandlers) in test_domain.registry.event_handlers
    )


def test_registering_an_event_handler_via_annotation(test_domain):
    try:

        class UserEventHandlers(EventHandler, part_of=User):
            pass

        test_domain.register(UserEventHandlers)

    except Exception:
        pytest.fail("Failed to register an Event Handler via annotation")

    assert (
        _fully_qualified_name(UserEventHandlers) in test_domain.registry.event_handlers
    )
