import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import DateTime, Identifier, String
from protean.utils.mixins import handle


class User(BaseAggregate):
    email = String()
    name = String()
    password_hash = String()


class Email(BaseAggregate):
    email = String()
    sent_at = DateTime()


class Registered(BaseEvent):
    id = Identifier()
    email = String()
    name = String()
    password_hash = String()


class Activated(BaseEvent):
    id = Identifier()
    activated_at = DateTime()


class Renamed(BaseEvent):
    id = Identifier()
    name = String()


class Sent(BaseEvent):
    email = String()
    sent_at = DateTime()


class UserEventHandler(BaseEventHandler):
    @handle(Registered)
    def send_activation_email(self, event: Registered) -> None:
        pass

    @handle(Activated)
    def provision_user(self, event: Activated) -> None:
        pass

    @handle(Activated)
    def send_welcome_email(self, event: Activated) -> None:
        pass


class EmailEventHandler(BaseEventHandler):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


class UserMetrics(BaseEventHandler):
    @handle(Registered)
    def count_registrations(self, _: BaseEvent) -> None:
        pass


class AllEventsHandler(BaseEventHandler):
    @handle("$any")
    def universal_handler(self, _: BaseEvent) -> None:
        pass


class UserAuditHandler(BaseEventHandler):
    """A `$any` handler scoped to a single aggregate via ``part_of`` (NOT the
    ``$all`` stream). Keyed under ``"$any"`` in ``_handlers``."""

    @handle("$any")
    def audit(self, _: BaseEvent) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(Activated, part_of=User)
    test_domain.register(Renamed, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.register(UserMetrics, part_of=User)
    test_domain.register(Email, event_sourced=True)
    test_domain.register(Sent, part_of=Email)
    test_domain.register(EmailEventHandler, part_of=Email)


def test_retrieving_handler_by_event(test_domain):
    test_domain.init(traverse=False)
    assert test_domain.handlers_for(Registered()) == {UserEventHandler, UserMetrics}
    assert test_domain.handlers_for(Sent()) == {EmailEventHandler}


def test_dispatching_an_unhandled_event_leaves_the_handler_map_unchanged(test_domain):
    """Dispatching an unhandled event adds no key to the handler map (#2448)."""
    test_domain.init(traverse=False)
    renamed = Renamed()
    assert test_domain.handlers_for(renamed) == set()

    assert UserMetrics._handle(renamed) is None

    assert set(UserMetrics._handlers) == {Registered.__type__}
    assert test_domain.handlers_for(renamed) == set()
    assert test_domain.handlers_for(Activated()) == {UserEventHandler}


def test_that_all_streams_handler_is_returned(test_domain):
    test_domain.register(AllEventsHandler, stream_category="$all")
    test_domain.init(traverse=False)
    assert test_domain.handlers_for(Renamed()) == {AllEventsHandler}


def test_that_all_streams_handler_is_always_returned_with_other_handlers(test_domain):
    test_domain.register(AllEventsHandler, stream_category="$all")
    test_domain.init(traverse=False)

    assert test_domain.handlers_for(Registered()) == {
        UserEventHandler,
        UserMetrics,
        AllEventsHandler,
    }
    assert test_domain.handlers_for(Sent()) == {EmailEventHandler, AllEventsHandler}


def test_that_part_of_any_handler_is_returned_for_its_streams_events(test_domain):
    """A ``@handle("$any")`` handler scoped to an aggregate via ``part_of`` is keyed
    under ``"$any"`` in ``_handlers``, not the concrete event ``__type__``. It
    was filtered out by ``handlers_for``, so it never fired under synchronous
    dispatch (``event_processing="sync"``), which routes through ``handlers_for``
    — even though it fired under async (Engine) dispatch, which does not.
    """
    test_domain.register(UserAuditHandler, part_of=User)
    test_domain.init(traverse=False)

    # Returned for every event on its aggregate's stream ...
    assert UserAuditHandler in test_domain.handlers_for(Registered())
    assert UserAuditHandler in test_domain.handlers_for(Activated())
    # ... but stays scoped to its aggregate (not a global handler).
    assert UserAuditHandler not in test_domain.handlers_for(Sent())


def test_that_part_of_any_handler_is_not_returned_for_external_events(test_domain):
    """A `part_of`-scoped `$any` handler must NOT fire for external events.

    External events (no ``part_of``) take the slow path and are matched by their
    concrete ``__type__``. An aggregate-scoped `$any` handler belongs to that
    aggregate's stream, so honouring `$any` on the external path would leak every
    unrelated event to it. Only `$all`-stream `$any` handlers apply globally.
    """

    class ExternalEvent(BaseEvent):
        foo = String()

    test_domain.register(UserAuditHandler, part_of=User)
    test_domain.register_external_event(ExternalEvent, "Bar.ExternalEvent.v1")
    test_domain.init(traverse=False)

    assert UserAuditHandler not in test_domain.handlers_for(ExternalEvent(foo="x"))
